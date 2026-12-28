# Applications: staging, previews, promote, production

The environment model of the applications (governance
[workflow.md](https://github.com/bearclave/governance/blob/main/standards/workflow.md),
Applications): the default branch `staging` runs in staging, `prod` runs in
production and moves only forward, by `promote.yml` as the GitHub App
`bearclave-promote`. This
page is how `static-web-app.yml` and `promote.yml` implement it; the
container side (`container.yml`, `app-home`) follows the same contract;
`container-app.yml` has only its checks so far.

## The contract of an application's `ci.yml`

| Event | Does | Environment, identity |
|---|---|---|
| pull request into `staging` | checks, tests, the build; a website gets a preview | `preview` (websites), staging identity |
| pull request closed | the preview is deleted | `preview` |
| push to `staging` | checks, the build once, deployment to staging, smoke test | `staging`, staging identity |
| push to `prod` (only the fast-forward of `promote.yml`) | the build of the staging run of the same commit to production, smoke test; nothing is built | `prod`, production identity |
| manual run on `staging` or `prod` | the same as a push there (a redeployment) | as the push |
| push of the tag `vX.Y.Z` (by `promote.yml`, after a green production run) | a container: the image of the commit gets the tag `:vX.Y.Z`; nothing is deployed. A website: no run (its caller has no tag trigger) | none (`GITHUB_TOKEN`, `packages: write`) |

## static-web-app.yml

The environment model is on when the caller passes `staging-swa-name`;
without it the workflow behaves as before v2.8 (deploy into `environment`
from the branch pushed, when `deploy-paths` changed).

**The build** is the artifact `site` of the run: `site.tar` (`app/` from
`app-location`, `api/` from `api-location`, `COMMIT` with the SHA) and its
sha256, kept `artifact-retention-days` (30, the organisation's artifact
retention; a pull request's one day). A
static site compiles nothing, so the build is the tree of the commit; it is
still built once and carried, so that production deploys exactly the bytes
staging served. The deploy jobs check the sha256 and that `COMMIT` is the
commit of the run.

**Production from the staging build.** On `prod` the job takes the newest
successful run of the caller's pipeline for the same commit on `staging`
(push or manual), refuses unless its job `deploy-staging` succeeded, and
downloads its artifact (`actions/download-artifact` with `run-id` and the
run's token, `actions: read`). `promote.py` picks the run by the same rule,
so both see the same build; only a newer successful staging run of the same
commit (a manual rerun in between) could differ, and that is the same
commit, deployed to staging and green. A commit status naming the run would
pin it exactly, but reading it needs `statuses: read`, which a caller
pinned before this release does not grant - and a reusable workflow whose
job asks for more than the caller grants fails as a whole, skipped job or
not. A commit whose build has expired cannot be deployed to production;
`promote.yml` refuses it first. Promote a newer commit of `staging` instead
(it contains the older one).

**Deployments never overlap.** `deploy-staging` and `deploy-prod` have their
own concurrency groups (`deploy-staging-<repository>`,
`deploy-prod-<repository>`), queued, never cancelled.

**noindex.** Staging and the previews are public on `*.azurestaticapps.net`.
The deploy job adds `X-Robots-Tag: noindex, nofollow` to `globalHeaders` of
the deployed copy of `staticwebapp.config.json`; the repository never carries
it: the site job fails a config with an `X-Robots-Tag` (global or in a
route) before anything is built, and the production job checks it again. The
smoke test checks the header: there outside production, absent in it.

**Previews.** A pull request gets the preview environment `pr<number>` of
the staging SWA. The Free plan allows three: when they are taken, the
pull request gets a warning and no preview (staging still checks the
deployment before production). Closing the pull request deletes its preview;
the delete refuses any name but `pr<number>`, because without
`--environment-name` the command deletes the production environment of the
SWA.

**Smoke test** (every deployment): the URL answers 200 within about four
minutes, the noindex header is as above, and when the URL is the site's root
the body is the `index.html` of the build. Staging uses `staging-url`
(empty: the URL the CLI prints), production `url`, a preview the URL the CLI
prints.

The front page is static, so it answers 200 even when every function refuses
its callers. When the build has the function of `api-smoke-path` (`/api/v`, the
visit measurement of the websites), the test therefore also sends it a `POST`
with `Sec-Fetch-Site: same-origin` and `DNT: 1`: 204 to the site's own `Origin`,
403 to a foreign one, three times in a row, because the functions of the
previous build may still answer right after a deployment. `DNT` makes the
function answer before it records anything. The contact form (it sends an
e-mail) and the heartbeat (an alert watches it) are never called. A function
with another contract needs `api-smoke-path: ""`; a build with an API but
without that function gets a warning.

**The link of a deployment:** each deploy job sets that URL as the URL of its
GitHub environment, so a pull request shows its preview as "View deployment"
and the environments page links staging and production. No comment is written
and no job needs `pull-requests: write`.

**Two subscriptions.** Staging, the previews and their cleanup sign in to
`staging-subscription-id`, production to `subscription-id`; without
`staging-subscription-id` both are `subscription-id`, as before v2.19. The
staging SWA of a website of the group `soctrine` is in its own `dev`
subscription. `subscription-id` may be empty while production does not
exist yet: pull requests and staging sign in to `staging-subscription-id`
only, and a production deployment with an empty one fails at sign-in
(`azure/login` refuses it without `allow-no-subscriptions`).

Inputs of the environment model, besides those of the production SWA:

| Input | Caller passes | Default |
|---|---|---|
| `staging-swa-name`, `staging-swa-resource-group` | `vars.STAGING_SWA_NAME`, `vars.STAGING_SWA_RESOURCE_GROUP` | - |
| `staging-url` | `vars.STAGING_URL` | the URL of the deployment |
| `staging-client-id` | `vars.AZURE_CLIENT_ID_STAGING` | - |
| `staging-subscription-id` | `vars.AZURE_SUBSCRIPTION_ID_STAGING`, where staging has a subscription of its own (the group `soctrine`: `dev`) | `subscription-id` |
| `staging-branch`, `prod-branch` | - | `staging`, `prod` |
| `staging-environment`, `preview-environment` | - | `staging`, `preview` (empty: no previews) |
| `preview-limit` | - | 3 |
| `api-smoke-path` | - | `/api/v` (empty: no API check) |
| `artifact-retention-days` | - | 30 |

## container.yml

The same contract for a container (`app-home`), with `environments: true`.
The build is the image `:sha-<commit>` in GHCR, pushed by the staging run;
there is no artifact, so the caller of `promote.yml` passes `artifact: ""`,
`staging-job: deploy` and `prod-job: deploy`.

| Event | Jobs | Does |
|---|---|---|
| push to `staging`, manual run on `staging` | `build`, `publish`, `deploy` | lint and tests, the image as `:staging` and `:sha-<commit>`, deployment to `staging`, smoke test |
| push to `prod`, manual run on `prod` | `prod-image`, `deploy` | `:sha-<commit>` must exist (its digest goes to the summary); deployment of `:sha-<commit>` to `prod`, smoke test; nothing is built |
| push of the tag `vX.Y.Z` (manual run on the tag: the same) | `version-tag` | the tagged commit must be on `prod`; `:sha-<commit>` is copied to `:vX.Y.Z` in the registry by digest (`docker buildx imagetools create`); an existing `:vX.Y.Z` of another digest fails, it never moves; nothing is built or deployed |

**Why production does not wait for the version.** `promote.py` tags
`vX.Y.Z` only after the production run is green (a version is what
production runs). Production therefore deploys `:sha-<commit>`, the image
staging ran, and the image gets its version when the tag is pushed: the
caller's `ci.yml` has `push: tags: ['v*']`. The tag is pushed with the App's
installation token, so its push starts a run (a push with `GITHUB_TOKEN`
would not). Tagging the image in `promote.py` instead would need `packages:
write` for the App and for the promote job, which neither has. The app
reports `version` = `sha-<commit>` in production, as in staging; the release
names the version.

If the tag run fails, production is not affected: run `ci.yml` by hand on
the tag `vX.Y.Z` (Actions, Run workflow, "Use workflow from" the tag). A
manual rerun of a staging run of the same commit rebuilds and overwrites
`:sha-<commit>` with an image of the same commit; if that happens between
the production run and the tag, `:vX.Y.Z` names the rebuild. That is
accepted: the same commit, deployed to staging and green.

## container-app.yml

The pipeline of an application on Azure Container Apps (`container-app`,
`app-soctrine`; default branch `dev`). For now it checks only: nothing is
built into a registry and nothing is deployed.

| Job | Runner | Does |
|---|---|---|
| `test` | the Mac mini in a repository of `RUNNER_MACMINI`, otherwise GitHub ([runners.md](runners.md)) | `npm ci --ignore-scripts`, then `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`; each of the four runs even when one before it failed, so a pull request shows every error at once |
| `gate` | GitHub | the required check `pipeline / gate` |

The contract of the repository:

- `package.json` with the scripts `lint`, `typecheck`, `test` and `build`;
  the workflow knows no tool of the application. A missing script fails its
  step.
- `engines.node` in `package.json`: `actions/setup-node` reads the Node.js
  version from it (input `node-version-file`, default `package.json`).
- `package-lock.json`: `npm ci` installs exactly it, without install scripts
  and without an npm cache (one saved on the Mac mini would be restored on
  GitHub).

Not yet: the image, its push, the deployments to `dev` and `prod`, the
smoke test and `promote.yml`. They arrive in a later release, with inputs
of their own, so that a caller of today keeps working.

## promote.yml

Runs by hand from `staging` (`promote.yml` of the application,
`workflow_dispatch`), in the environment `promote`, one at a time per
repository (job concurrency `promote-<repository>`). `src/promote.py`:

1. The commit is `sha` (a full SHA, checked first) or the head of
   `staging`; it is on `staging`, and `prod` is its ancestor (a fast-forward).
2. The newest successful run of `workflow` (`ci.yml`) for the commit on
   `staging` (push or manual) has a successful job `staging-job`
   (`deploy-staging`): a run that did not deploy staging, or a run of a tag
   called `staging`, does not count. Its build `artifact` (`site`) is there
   and does not expire within the hour.
3. The version: `version`, or the next one from the pull request titles since
   the last tag (`src/release_version.py`); only `docs`, `test`, `ci`,
   `chore` since the last tag is refused unless a version is given.
4. As `bearclave-promote` (an installation token for this repository only:
   `contents`, `workflows` write; masked in the log): `prod` is created or
   fast-forwarded (`force: false`).
5. It waits (`wait-minutes`, 20) for the production run of the commit. Only
   when that run is green does it create the annotated tag `vX.Y.Z` and the
   release with generated notes: a release is what production runs. A red
   or unfinished production run tags nothing; promote again once it is
   green (prod is already at the commit, so only the tag and release follow).
   For a container, the tag's push makes `container.yml` tag the image
   `:vX.Y.Z` ([container.yml](#containeryml)).

Each step is skipped when it is done already, so a rerun completes the
promotion; a given `version` already on the commit is accepted. `dry-run`
checks and shows the plan without signing in.

### The App and its key

`promote.py` signs in as the GitHub App **`bearclave-promote`**, not as
`bearclave-bot`: the bot's key opens every repository and moves the `v2`
tag of this repository, and an environment of an application must not
reach it. `bearclave-promote` has the repository permissions Contents and
Workflows (write) and Metadata (read), nothing else, and is installed only
on `app-home`, `app-web-bearclave`, `app-web-matejhrabalek` and
`app-web-matejkamila`. Its key, App ID and installation ID are the secrets
`github-app-key`, `github-app-id`, `github-app-installation-id` of the Key
Vault `kv-ghpromote-sec-weu-001`, a vault of its own (input `vault`), which
only the promote identities read (Key Vault Secrets User on that vault).
The App is created by the owner (`promote-1-github-app.sh`, the procedure
in [`iac-github` docs/setup.md](https://github.com/bearclave/iac-github/blob/main/docs/setup.md#2-github-apps)).

**The identity is bound to this workflow.** A plain federated credential
on `environment:promote` would let any job of the application in that
environment sign in (bearclave/ci#40). The promote identities therefore
have an Entra flexible federated identity credential (preview, Graph beta;
`github.jobWorkflowRef` of `entra/applications` in `terraform-modules`, set in
`iac-identity`) that requires, besides the subject, the repository and
owner IDs and a released `promote.yml` of `ci`:

```text
claims['sub'] eq 'repo:bearclave@328058774/<repository>@<repository id>:environment:promote'
  and claims['repository_id'] eq '<repository id>'
  and claims['repository_owner_id'] eq '328058774'
  and claims['job_workflow_ref'] matches 'bearclave/ci/.github/workflows/promote.yml@refs/tags/v*'
```

`job_workflow_ref` is the reusable workflow and its ref, by name
(`bearclave/ci/.github/workflows/promote.yml@refs/tags/v2.9.1`). Owner,
repository and file are exact, so a workflow of another owner or repository
does not match; the wildcard is only on the tag and covers every exact pin
and `v2`, so the credential is never re-created for a release. Only the
owner and `bearclave-bot` (the job `release` on `main`) create `v*` tags in
`ci`. A job that runs anything else in the
environment `promote`, or calls `promote.yml` from a branch, is refused at
sign-in. Customising the OIDC subject with `job_workflow_ref` instead would
change the subject of every job of the repository and with every release;
it is not used.

## Rollback

`prod` never moves backwards and an old build is never redeployed by hand:
the rollback is a `revert:` pull request into `staging`, its staging
deployment and smoke test, then `promote.yml` (a patch release). Everything
else merged into `staging` since goes with it; revert that too or wait with
the merge. A failed production deployment of a good commit (a transient
error) is a manual run of `ci.yml` on `prod`, which deploys the same build
again.

## Accepted risk: previews

The previews use the staging identity, and the deployment token of the
staging SWA deploys any of its environments, the staging site included: a
pull request can overwrite staging until the next push to `staging`. That is
accepted: production never takes what staging serves (it deploys the build
artifact of the staging run), only the owner pushes, and a separate SWA for
previews would need a second resource and identity for no gain in
production. The environment `preview` admits runs of pull requests through
the deployment branch rule `refs/pull/*/merge`, which GitHub matches against
`GITHUB_REF` of a `pull_request` run (docs.github.com, Deployments and
environments: "Adding another branch rule for `refs/pull/*/merge` would also
allow workflows triggered by `pull_request` events").

## What the repository needs

Set in `iac-github` and `iac-azure` (identities in [identities.md](identities.md)):

| What | Value |
|---|---|
| Default branch | `staging` |
| Environments | `staging` (deployment branch `staging`), `preview` (`refs/pull/*/merge`), `prod` (`prod`), `promote` (`staging`) |
| Repository variables | `AZURE_CLIENT_ID` (production deploy), `AZURE_CLIENT_ID_STAGING` (staging and previews), `AZURE_CLIENT_ID_PROMOTE`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `STAGING_SWA_NAME`, `STAGING_SWA_RESOURCE_GROUP`, `STAGING_URL`; `AZURE_SUBSCRIPTION_ID_STAGING` where the staging SWA is in another subscription |
| Ruleset on `prod` | creation, update, deletion and non-fast-forward restricted; the only bypass is `bearclave-promote` (no owner bypass) |
| Tag creation | `bearclave-promote` may create `v*.*.*` in the applications (the owner-only `version-tags-creation` stays for every other repository) |
| No tag `staging` or `prod` | a tag ruleset on `refs/tags/staging` and `refs/tags/prod` (creation restricted, no bypass), so that no ref is ambiguous with the branches |
