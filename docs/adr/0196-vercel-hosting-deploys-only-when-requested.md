# Vercel Hosting Deploys Only When Requested

**Status**: Accepted; implementation present. Adds **Vercel Hosting** to [ADR 0177](0177-hosted-apps-are-deployed-from-an-image-built-once-in-ci.md) and leaves the Factory Host path unchanged for projects that do not use it. Builds on [ADR 0130](0130-host-configuration-in-the-factory-dashboard.md), [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md), and [ADR 0182](0182-project-environments-live-in-the-project-store.md). **Superseded by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — Project Adoption, Implementation Comparison, Project Absorption and Factory Feature ownership are removed; existing rows remain untouched.

**Amended by [ADR 0199](0199-manual-external-data-refresh-and-direct-bulk-transfers.md)**: external-data refresh, including deployment status, requires an explicit operator Refresh. The automatic deployment-status polling described below is superseded policy and remains an implementation gap.

A Factory Project can deploy its web app to Vercel instead of the Factory Host. The operator signs in once in **Factory Settings → Integrations → Connections → Vercel**, links each Factory Project to an existing Vercel project, and clicks **Deploy to Vercel** for one selected commit. Commits, pull requests, and merges start no Vercel build.

## Context

- The operator makes frequent commits to Factory Projects. A Vercel Git integration that deploys every push would spend the Hobby plan's build allowance on intermediate commits that nobody wants to run.
- Factory already has one place for host-wide credentials (Connections) and one Project Store for project facts (`factory.db`). A second credential model or a repository file holding a Vercel token would duplicate both.
- `projects verify` deploys with `deploy-app` and reads `/api/health`; that is the right gate for a Hosted App on the Factory Host and the wrong one for a project that only deploys on request.
- Vercel's **Sign in with Vercel** OAuth path requires a registered Vercel App with its own client id and callback. Its official CLI already implements the OAuth 2.0 Device Authorization flow (RFC 8628), which needs no callback and matches a Dashboard button.

## Decisions

1. **One host-wide connection through the official CLI device flow.** The Factory Backend asks Vercel's discovery document for the device and token endpoints and uses the Vercel CLI's public client id. The access token, refresh token, expiry, account, teams, and selected team live in `factory.db`. The browser receives only the user code and verification URL; tokens are never returned by an API. An expired access token is refreshed before use; a failed refresh reports an expired connection instead of silently retrying.
2. **The link is a Project Store record.** `projects/<repo>/vercel.yml` holds the Vercel project id and name, the Vercel repository id, the selected team, the production branch, and whether automatic deployments are disabled. It contains no secret, so the CLI reads it through the same Project Store (local or remote) as the Project Feature Manifest. Deployment facts — the latest deployment id, URL, commit, state, and error — live in `factory.db` and may be lost without losing the link.
3. **A link must name the same repository.** Linking reads the Vercel project's GitHub link and refuses a project connected to a different repository or not connected at all. It also reads `vercel.json` from the production branch and records whether automatic deployments are already off.
4. **Automatic Git deployments are turned off before the first deploy.** The documented Vercel switch is `git.deploymentEnabled: false` in `vercel.json`. The explicit **Disable automatic deployments** action merges that key into the existing file (or creates the file) on the production branch and removes the Factory-owned `.github/workflows/factory-image.yml`, which Vercel-hosted projects no longer need. A deploy is refused while the branch's `vercel.json` still allows automatic deployments. This is a repository write, so it is an operator action, not part of linking or verification. Verification treats the removed workflow as an optional payload file for a Vercel-hosted project; `projects sync` can still restore it, and running the preparation action removes it again.
5. **Deploying is an explicit API deployment.** `Deploy to Vercel` creates one `POST /v13/deployments` with `target: production` and a `gitSource` pinned to the selected full commit, after confirming the commit exists. The Vercel project must already be imported and connected to the repository on Vercel; the Factory does not create Vercel projects. The panel shows the deployment URL, state, commit, refresh, and cancel.
6. **Verification stops at the gate for a Vercel-hosted project.** `projects verify` still checks out and checks the default-branch commit and records features, but its deploy and health steps are reported as skipped because deployment is requested from the Dashboard. It does not require the Factory Host SSH key, App Base Domain, or pinned host key for such a project.
7. **Vercel Hosting is its own environment name.** It replaces the Factory Host **Staging Environment** for a linked project. It is not the **Staging Factory**, the **Live Factory**, or the Factory Dashboard's production URL.
8. **Plan limits are stated, not worked around.** Vercel Hobby is for personal, non-commercial use and its Git deployment path excludes private organization repositories. The Dashboard states this; the Factory does not add a fallback deployment path or hidden build setting. If the plan or its allowance does not fit, the project can keep using the Factory Host.

## Alternatives

- **Sign in with Vercel OAuth App.** Rejected for now: requires registering a Factory-owned Vercel App, a public callback URL, and a client secret. The device flow is the official CLI flow and needs none of them.
- **Deploy by rebuilding on every push and letting Vercel ignore builds.** Rejected: ignored builds still create deployments and rely on a second setting; `git.deploymentEnabled: false` is the documented switch that prevents the Git deployment from being created.
- **Deploy a prebuilt artifact uploaded from the Factory.** Rejected for this decision: it moves the build to the Factory Host or a sandbox and changes where quota is spent. It remains a possible later optimization.
- **Store the link in the project repository.** Rejected: the Vercel project id is a host fact, and a repository copy would diverge per operator and leak hosting topology.
- **Keep deploying every verified commit to the Factory Host as well.** Rejected for Vercel-hosted projects: two hosting paths would disagree about which URL is current and would spend both build allowances.

## Consequences

- The Dashboard needs Vercel to be reachable and the connection to be valid. A Vercel outage does not affect sandboxes, the Factory Host, or verification's gate.
- A disconnected Vercel account leaves links and deployment history in place; deployments fail with a reconnect message instead of being lost.
- `projects sync` can restore the removed `factory-image.yml`; a Vercel-hosted project should not run it for that file. The preparation action can be run again and removes it again.
- The first preparation commit may itself be the last push Vercel sees before the new `vercel.json` takes effect. That is one explicit action, not per-push behaviour.
- Deployment state is refreshed only when the panel asks or polls an active deployment; the Factory Host does not run a Vercel webhook receiver.
- Rollback is deploying an earlier commit with **Deploy to Vercel**; it creates a new Vercel deployment.

## Verification

Unit tests cover device-flow polling and interval handling, token refresh before an API call, the repository-match refusal, preparation merging `vercel.json` and deleting the workflow, the automatic-deployments refusal, explicit deployment creation with the pinned commit, route error mapping, token non-disclosure, and `projects verify` skipping the host deploy. Live verification remains operator-run: sign in with a real Vercel account, link one project, prepare its repository, confirm a push creates no build, deploy one commit, and confirm the deployment URL and commit in the Dashboard.
