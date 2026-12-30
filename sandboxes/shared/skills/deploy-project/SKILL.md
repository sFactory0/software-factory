---
name: deploy-project
description: Deploy a project to the Factory Host with deploy-app when the operator asks to put it online, launch it, or deploy it; pushes the exact checked commit, runs deploy-app, and reports the Hosted App URL and /api/health.
---

# Deploy a Project

`modal-sandbox deploy-app` deploys a GitHub repository to the Factory Host as a **Hosted App**. It pulls the GHCR image CI built for the exact commit, applies migrations through the project's compose `migrate` service, starts the app and routes it through the Host ingress proxy.

For deployment options and what each stage does, read `docs/guides/applications.md` (deploying) and `docs/guides/cli.md` (deploy-app). This skill holds the order and the gotchas.

## Where you run it

- In an Admin Sandbox (`echo $ADMIN_SANDBOX` prints `1`), or on the Factory Host: run the steps yourself.
  - The sandbox receives the Factory Host SSH connection and runs the privileged steps on the Factory Host, where the deploy credentials stay.
  - The Factory Host needs nothing installed or copied.
- In a non-admin project sandbox: do the local checks and push the commit, then give the operator the exact deploy command and stop. A non-admin project sandbox holds no deploy credentials by design.
- A sandbox launched before the marker existed has no marker; relaunch it with `--admin` or "Is this admin sandbox?" checked to run the steps, or use the operator handoff from a non-admin sandbox.

## Steps

1. **Check and push the exact commit.**
   - The default branch on GitHub holds the commit to deploy. Push that exact commit; do not deploy a different branch head and call it checked.
   - Run the project's own checks that cover the change and record any skipped or failed check before deploying.
2. **Confirm staging sign-up.** With auth, confirm whether the operator wants sign-up open (`SIGNUP_OPEN=true`) or closed with an allowlist (`SIGNUP_OPEN=false` and `SIGNUP_ALLOWLIST`) before deployment. If auth is absent, explain the app's public access and get explicit agreement.
3. **Deploy the exact commit.** Run:

   ```bash
   modal-sandbox deploy-app --repo <owner>/<repo> --commit <sha>
   ```

   - Add `--build-on-host` only when CI or GHCR is unavailable.
   - Add `--skip-migrate` only when the operator asks; migrations normally run through the compose `migrate` service.
   - Resource Plane resources stay available through `create-db`/`create-s3`; repository secrets and environment values move with `push-repo-env`/`pull-repo-env` and the Secrets Store.
4. **Read deployment evidence.**
   - `deploy-app` reports the Hosted App URL and reuses the project's `/api/health` readiness check. Read the URL and `/api/health` result; confirm the expected database and storage checks are reported.
   - A deployment that is live but whose `/api/health` reports a dependency unavailable or a migration failure is not finished; report the named check and fix it before claiming success.
5. **Report** as [Report the result](#report-the-result) lists.

## Report the result

Report:

- the Hosted App URL and exact deployed commit;
- the `/api/health` result, including any degraded check and its reason;
- the staging sign-up policy;
- local check results, migration state and anything not checked;
- skipped stages and the next command with where it runs.

## When it fails

| What you see | What it means | What to do |
|---|---|---|
| `Staging Key is missing` or `is encrypted to age1... but this Staging Key is age1...; they differ` | The environment cannot decrypt `staging.env`, or the sandbox holds an older key. | Ask the operator to refresh the credential or relaunch the sandbox from the current Factory image; the key's public half is in the dashboard under Settings (Host Configuration). |
| The Resource Plane admin token is rejected | The stored token is stale. | Report it; the operator refreshes credentials in the dashboard. Credentials stay on the machine that already holds them. |
| `No Hosted App image workflow run exists` | The project has no `.github/workflows/factory-image.yml` workflow for the image yet. | Copy the workflow from the App Template into the project and push it, or deploy with `--build-on-host`. Report which one you used. |
| `Hosted App CI image build failed: <url>` | CI could not build the commit. | Report the run URL, fix the workflow or build error, then deploy the commit again. |
| `Remote directory exists and is not a git clone; ownership could not be verified` or `Cannot verify ownership of the existing Hosted App` | The host directory is not provably this app's. | Report the path and stop; the directory stays untouched. |
| `/api/health` reports `database: unavailable` | Migrations did not run or the database is unreachable. | Check the `migrate` service and `DATABASE_URL`; apply migrations or fix the environment, then check health again. |

## Boundaries

- Run the factory CLI where it is installed. When a command cannot run where you are, hand the operator the exact command instead of installing tools or copying credentials onto the Factory Host.
- A deploy comes from the pushed repository with `--repo`; there is no folder deploy.
- Never place Factory Host credentials, `staging.env`, or Staging Credentials in the project repository or a Development Sandbox.
- Ask the operator with [`detailed-questions`](../detailed-questions/SKILL.md), which owns the question channel and format.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the failing command and its error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate is not a bug.
