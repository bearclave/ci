# Repository types

<!-- Standard of bearclave/governance (standards/repo-types.md). In other repositories this is a managed copy - change it in governance. -->

What a repository must have, by the custom property `pipeline` it calls.
On top of what every repository has ([repositories.md](https://github.com/bearclave/governance/blob/main/standards/repositories.md#what-every-repository-contains)).
A missing item is a `Debt` issue in that repository.

## IaC: `terragrunt`, `terragrunt-home`

`iac-azure`, `iac-github`, `iac-home` and the repositories of the Microsoft
cloud, one per security domain and apply identity:

| Repository | Manages | Providers |
|---|---|---|
| `iac-identity` | applications and service principals (with federated credentials, certificates, API permissions), directory and custom roles, groups and their members, enterprise and SAML applications, the Entra policies but Conditional Access | `azuread`, `msgraph`, `azurerm` |
| `iac-conditional-access` | Conditional Access and what it uses: named locations, authentication strengths and contexts | `msgraph`, `azuread` (lookups) |
| `iac-intune` | Intune and Defender for Endpoint: compliance, configuration, endpoint security, app protection, apps, update rings | `microsoft365wp`, `msgraph`, `azuread` (lookups) |
| `iac-exchange` | Exchange Online and Defender for Office 365 | `exo`, `azuread` (application access) |
| `iac-purview` | sensitivity labels and their policies, DLP, retention, alert policies | `scc` (`bearclave/scc`) |
| `iac-sentinel` | the content of Microsoft Sentinel: data connectors, analytic rules, hunting queries, parsers, watchlists, automation rules, workbooks, playbooks | `azurerm`, `azapi`, `azuread` (lookups) |

Teams, users, guests, licences and the organisation settings are not in
code ([code/m365.md](https://github.com/bearclave/governance/blob/main/standards/code/m365.md#in-code-and-out-of-code)). A domain that
moves between repositories follows
[code/terragrunt.md](https://github.com/bearclave/governance/blob/main/standards/code/terragrunt.md#handing-a-unit-over-to-another-repository).

| Item | Rule |
|---|---|
| Pipeline | `ci.yml` from [templates/workflows/](https://github.com/bearclave/governance/tree/main/standards/templates/workflows/); plan on the pull request, apply from `main` ([pipelines.md](https://github.com/bearclave/governance/blob/main/standards/pipelines.md)); `subscription-id` empty where the repository manages no Azure resource |
| Drift | weekly, read-only identity, red on any difference (`drift.yml`, or the schedule in `ci.yml` for `terragrunt-home`); the Microsoft cloud repositories staggered over the week ([code/m365.md](https://github.com/bearclave/governance/blob/main/standards/code/m365.md#drift)) |
| Environment | `<subject>-prod` (`azure-prod`, `github-prod`, `home-prod`, `identity-prod`, `conditional-access-prod`, `intune-prod`, `exchange-prod`, `purview-prod`, `sentinel-prod`), deployment branches `main` only, in `iac-github` |
| Identities | a plan and an apply identity ([identities.md](https://github.com/bearclave/governance/blob/main/standards/identities.md)), variables `AZURE_CLIENT_ID_PLAN` and `AZURE_CLIENT_ID_APPLY` |
| Versions | `.github/tool-versions.env` (Terraform, Terragrunt, trivy with sha256); providers exact in `account.hcl` ([toolchain.md](https://github.com/bearclave/governance/blob/main/standards/toolchain.md)) |
| Lock files | `.terraform.lock.hcl` committed in every unit, hashes `linux_amd64`, `darwin_arm64` and `linux_arm64` |
| Layout | `root.hcl`, `account.hcl`, `_common/` (`units/`, `deps/`, `templates/`), `infrastructure/`; no `tools/`, no `deploy/`; no `imports.hcl`, `moves.hcl`, `removed.hcl` on `main` after the apply ([code/terragrunt.md](https://github.com/bearclave/governance/blob/main/standards/code/terragrunt.md)) |
| Collections | the Microsoft cloud repositories: collection units of `definitions/<key>.yaml`, the schema of each in `.github/schemas/`, `.vscode/settings.json` mapping them, one page per collection in `docs/` ([code/terragrunt.md](https://github.com/bearclave/governance/blob/main/standards/code/terragrunt.md#collections)) |
| Modules | from `terraform-modules` at a tag (`modules_ref` in `account.hcl`), in `_common/units/<module>.hcl`, never a local path |
| Properties | `touches-production=true`; `bearclave/ci` at `@v2` |
| Docs | README Pipeline table with every trigger and identity; `docs/setup.md` (bootstrap as a procedure with its commands: state, identities, environment); `docs/identities.md` ([identities.md](https://github.com/bearclave/governance/blob/main/standards/identities.md#documented-in-the-repository)); `docs/manual-steps.md` and `docs/out-of-scope.md` in every IaC repository (`Nothing.` when empty); `docs/<collection>.md` per collection |
| State moves | `.github/state-moves.yaml` while a moved unit waits for its apply |

## Modules: `terraform-modules`

| Item | Rule |
|---|---|
| Pipeline | fmt, validate, tflint, trivy config, `terraform test`, terraform-docs up to date, conventions |
| Layout | `modules/<platform>/<module>/` (`modules/azure/key-vault/`), `modules/<platform>/_common/`, `modules/_empty/`; `docs/catalog.md` generated; skeleton [templates/terraform-module/](https://github.com/bearclave/governance/tree/main/standards/templates/terraform-module/) |
| Rules | [code/terraform.md](https://github.com/bearclave/governance/blob/main/standards/code/terraform.md): no defaults, no `any`, provider lower bounds, a README with the terraform-docs block per public module, tests in `_common/` |
| Releases | one tag for the repository, `vX.Y.Z` ([versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md)); consumers pin it in `account.hcl` |
| Properties | `touches-production=false`: every consumer pins a tag, nothing runs from `main` |

## Application: `static-web-app`, `container`, `container-app`

| Item | Rule |
|---|---|
| Tests | in `tests/` (or the site's `tools/` checks for a static site), run in the pipeline on every pull request |
| Branches | default `staging` (`dev` in the group `soctrine`), production `prod`, moved only by `promote` ([workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md#applications-staging-and-prod)) |
| Environments | `staging` (deployment branch `staging`), `prod` (`prod`), `promote` (`staging`); a website also `preview` (`refs/pull/*/merge`) |
| Staging | a website: a Static Web App of its own (Free) in `rg-web-staging` of the production subscription, on its `*.azurestaticapps.net` name, with its own contact form Logic App; noindex added to the deployed config, never committed; a website of the group `soctrine`: a `dev` Static Web App in its own `dev` subscription, not in `rg-web-staging` of the production subscription. A container: the staging container on its host |
| Deploy | a pull request: a preview (websites); `staging`: build once, deploy to staging; `prod`: the same build to production, no rebuild |
| Identity | a deploy identity per environment: production federated on `environment:prod`, staging on `environment:staging` (and `environment:preview`); a promote identity on `environment:promote` that reads only the key of the App `bearclave-promote` ([identities.md](https://github.com/bearclave/governance/blob/main/standards/identities.md)); an application on the NAS: the environment secret `DEPLOY_KEY` of each environment, an SSH key with a forced command ([security.md](https://github.com/bearclave/governance/blob/main/standards/security.md#secrets)) |
| Smoke test | after every deployment: the site or the service answers and serves the new version, noindex outside production only; a failure makes the run red. An application on the NAS (`app-home`) deploys from the NAS runner and is read through the router's reverse proxy; the image's `HEALTHCHECK` decides when the deployment is done |
| Artefact | built once per commit on `staging` and deployed unchanged to production: a website the artifact `site` of its staging run (kept 30 days, the artifact retention of the organisation; an older commit is not promoted), a container the image tagged with the commit and the version (`vX.Y.Z`), never only a branch name |
| Release | `promote` ([versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md#applications)): fast-forward of `prod`, then, once production is deployed, tag `vX.Y.Z` and release by `bearclave-promote` |
| Rollback | forward only: a `revert:` pull request into `staging`, then `promote`; `prod` never moves back. A failed production deployment of a good commit: a manual run of `ci` on `prod` (the same build again). Written in the README |
| Dependencies | `.github/dependabot.yml` for each ecosystem it has, compose images included; none without packages ([templates/dependabot.yml](https://github.com/bearclave/governance/blob/main/standards/templates/dependabot.yml)) |
| Properties | `touches-production=true`; `bearclave/ci` at `@v2` |
| Docs | README: what runs where (staging, production), how to run it locally, how to ship to staging and promote, the smoke test, rollback |

`container-app`: a container on Azure Container Apps, in TypeScript on
Node.js (`app-soctrine`, [code/typescript.md](https://github.com/bearclave/governance/blob/main/standards/code/typescript.md)). Where it
differs from the table above:

| Item | Rule |
|---|---|
| Tests | lint, type check, tests and build as the npm scripts `lint`, `typecheck`, `test` and `build`, run on every pull request and on every push to `dev` |
| Branches | default `dev`, production `prod` ([workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md#applications-staging-and-prod)) |
| Deploy, Identity, Smoke test, Artefact, Release, Rollback | arrive with the deployment workflow in `bearclave/ci` before the first deployment |

A new kind of application (Azure Functions, a container on another host)
gets its shared workflow in `ci` and its row here before the first
deployment.

## Know-how, tools and providers: `checks`

`governance`, `knowhow`, `.github`, `vs-code-extensions`,
`office-templates`, `content-sentinel`, `terraform-provider-scc`, `app-nas`
and the repositories `dev-*`. `content-sentinel`, the catalogue of all
Sentinel content in the format of `iac-sentinel`, deploys nothing: pipeline
`checks` without a command, and `pr / check` validates every file against the
schemas (`collection-schema`). `iac-sentinel` holds only what is deployed
([code/sentinel.md](https://github.com/bearclave/governance/blob/main/standards/code/sentinel.md#content-sentinel)). A script that a
document of another repository names exists in `tools/<repository>/` of the
know-how repository.

| Item | Rule |
|---|---|
| Pipeline | `checks.yml`: security scan, ESLint where there is JavaScript, the repository's own command (tests, generators up to date) |
| Docs | Markdown rules of [documentation.md](https://github.com/bearclave/governance/blob/main/standards/documentation.md#markdown); links work |
| Releases | only where something is consumed by reference ([versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md)) |
| Properties | `touches-production=false` for every `checks` repository, `app-nas` included; `direct-commit=true` only where the owner writes straight to `main` |

What differs, by repository:

| Repository | What it is | In addition |
|---|---|---|
| `terraform-provider-scc` | the fork of a Go provider (public, group `bearclave-infrastructure`), consumed by `iac-purview` as `bearclave/scc` from the Terraform Registry | README in the structure of [documentation.md](https://github.com/bearclave/governance/blob/main/standards/documentation.md#readme-structure), the generated provider pages in `docs/` linked as one folder; command in `ci.yml`: `go vet`, `go test`, golangci-lint, generation and docs without a diff; its own `tools/release.sh vX.Y.Z` ([versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md#releasing)) |
| `app-nas` | what runs on the home NAS outside Terraform: Vector, acme.sh, the self-hosted runner and the deployment user of `app-home` (group `applications`, runner group `nas`); and the runner VM of the Mac mini (runner group `macmini`) | the files under `deploy/` and `docs/setup.md`, `deploy.md`, `runner.md`, `macmini.md`; deployed over SSH by hand, so no `promote`, no `staging` and `prod`: default branch `main` |
| `dev-*` | test twins in `dev-infrastructure` ([repositories.md](https://github.com/bearclave/governance/blob/main/standards/repositories.md#groups-and-names)): `dev-ci`, `dev-terraform-modules` | a `checks` repository like the others: `tools/sync.py <name>` and `ci.yml` from [ci-checks.yml](https://github.com/bearclave/governance/blob/main/standards/templates/workflows/ci-checks.yml), a README saying what it is a twin of; without them no pull request merges (required checks), which is a `Debt` issue, not an exemption |

## Shared workflows: `ci`

| Item | Rule |
|---|---|
| Pipeline | its own `ci.yml`: unit tests, self-tests of the checks, generated workflows up to date (`tools/build.py --check`) |
| Releases | `vX.Y.Z` by the job `release` after each merge with a release effect, and the major tag `vX` moved with it ([versioning.md](https://github.com/bearclave/governance/blob/main/standards/versioning.md#releasing)) |
| Tests | an end-to-end test of the release flows (`promote`, `release`) against a local bare repository |
| Identities | one bot identity per workflow purpose, each in its own environment |
| Docs | README per workflow; `docs/identities.md`, the inventory of every identity a workflow uses |
| Properties | `touches-production=true`: an apply pipeline runs its code |
