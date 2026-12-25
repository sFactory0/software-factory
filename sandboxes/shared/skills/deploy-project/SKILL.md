---
name: deploy-project
description: Deploy a Factory Project to its hosting target (Factory Host subdomain or Vercel) when the operator asks to put it online, launch it, or deploy it; covers where to run it, the operator's approvals, `projects verify`, deployment evidence, and the known failures.
---

# Deploy a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status <repo> --dir .` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

The report's **Deployed app** section names the hosting target:

- source `Hosted App /api/health` is a Factory Host deployment;
- source `Vercel Hosting link`, `Vercel deployment`, or `Vercel deployment + /api/health` is a Vercel-hosted project.

`modal-sandbox projects verify <repo> [feature...]` always runs the gate (install, typecheck, production build, payload check) and records the verified features. What follows the gate depends on hosting:

- **Factory Host:** verify deploys the exact commit it checked, reads `/api/health`, and only then records features. The deploy pulls the GHCR image CI built for that commit and waits for it (up to about 15 minutes).
- **Vercel:** verify records features after the gate and reports `deploy` and `health` as `SKIPPED`, because a Vercel deployment is requested from the Factory Dashboard (ADR 0196). Deploy the checked commit yourself, then read its deployment and health evidence back with `projects status` on the Factory Host.

For the options and what each stage does, read `docs/guides/connecting-projects.md` (verify section) and `docs/guides/applications.md` (deploying). This skill holds the order and the gotchas.

## Where you run it

- In a factory-repository Development Sandbox (`echo $FACTORY_REPOSITORY_SANDBOX` prints `1`), or on the Factory Host: run the steps yourself.
  - The sandbox receives the Factory Host SSH connection and runs the privileged steps on the Factory Host, where the deploy credentials stay.
  - The Factory Host needs nothing installed or copied.
- In a project sandbox: do steps 1 to 4, then give the operator the exact step 5 command and stop. A project sandbox holds no deploy credentials by design.
- A Vercel deployment is an operator action in the Factory Dashboard. Prepare the steps and hand over the deployment; do not call the Vercel API from a project sandbox.
- A factory-repository sandbox launched before the marker existed has no marker; the operator relaunches it from outside.

## Steps

1. **Push.**
   - The default branch on GitHub holds the commit to deploy and `modal-sandbox projects sync <repo> --check --dir <checkout>` is clean.
   - A package the project pins must be a released tarball, never a locally packed one: the deploy builds from GitHub.
2. **Connect and detect.** `modal-sandbox projects connect <repo>`, then `detect <repo>`.
   - A repository that still needs Factory Features follows the `adopt-project` skill first.
   - Done when the operator has confirmed the feature list.
3. **Provision, after the operator confirms.**
   - Resources are created only after the operator confirms the exact adoption text, either through the Factory Dashboard or the guided `adopt-project` skill.
   - Tell them what the confirmation will create, then continue with independent work while they answer.
   - Use the Project API through `adopt-project` or the dashboard; provisioning requests from the CLI are routed to the Factory Host.
   - Done when the provision report says `staging.env` was written.
4. **Confirm staging sign-up.**
   - With auth, new staging configuration opens sign-up to any email by default (ADR 0178). Confirm whether the operator wants to keep it open or close it with `--no-signup-open` and an allowlist.
   - If auth is absent, the application has no sign-up gate; explain its public access before deployment and get explicit agreement.
5. **Verify and deploy.**
   - Run `modal-sandbox projects verify <repo> <feature...>`. `mobile` and `agent-skills` are recorded from their presence markers; the gate still typechecks and builds the project. Do not claim features are recorded until the gate succeeds.
   - **Factory Host:** the same command continues to deploy and health-check. The report names the URL and the exact commit it deployed. A live URL without a recorded feature is not a finished deployment.
   - **Vercel:** verify stops after recording. The operator links the Vercel project once and runs **Disable automatic deployments**, then chooses the commit verify recorded and clicks **Deploy to Vercel** in the Factory Dashboard. The deployment history lives on the Factory Host, not in the sandbox.
6. **Read deployment evidence.**
   - Run `modal-sandbox projects status <repo>` where the Vercel deployment history is reachable (the Factory Host or the Dashboard). It reports the deployed commit, Vercel state, URL, and, once ready, `/api/health` with the required resource checks.
   - For a Factory Host deploy, the verify report already contains the URL and health result; confirm the recorded features with status.
7. **Migrations are not automatic on Vercel.**
   - A Vercel deployment does not run the Factory Host `migrate` service.
   - When the project records `database` or `auth`, apply the project's migrations against the staging database on the Factory Host, or from a factory-repository Development Sandbox through the Factory Host, before expecting `checks.database` to be `ok`.
   - The health failure names this when migrations are missing.
8. **Report** as [Report the result](#report-the-result) lists.

## Report the result

Report:

- the hosting target, URL and deployed commit;
- the staging sign-up policy;
- local gate results, deployment health checks and migration state;
- the features actually recorded in the Project Store (read them back with `modal-sandbox projects status <repo>`);
- skipped stages and anything you did not verify;
- any retry receipt, and the next command with where it runs.

A live URL without a recorded feature is not a finished deployment.

## When it fails

| What you see | What it means | What to do |
|---|---|---|
| `Project sandboxes are refused` | You are in a project sandbox. | Give the operator the step 5 command. |
| `is encrypted to age1..., but this Staging Key is age1...; they differ` | This sandbox holds an older Staging Key than the Factory Host. | Ask the operator to relaunch the sandbox; the key's public half is in the dashboard under Settings (Host Configuration). |
| `Staging Key is missing` | This is not a factory-repository sandbox, or the key was never set. | Hand the step to the operator. |
| The Resource Plane admin token is rejected | The stored token is stale. | Report it; the operator refreshes credentials in the dashboard. Credentials stay on the machine that already holds them. |
| `No Hosted App image workflow run exists` | The project has no CI workflow for the image yet. | Run `modal-sandbox projects sync <repo>` and push it, then rerun verification. This only applies to a Factory Host deploy. |
| `Hosted App CI image build failed: <url>` | CI could not build the commit. | Report the run URL, fix the workflow or build error, then rerun verification. |
| `deploy-app reported <sha>, not the verified commit <sha>` | The deploy resolved a different commit than the gate checked. | Do not record or claim the deployment; run verify again. |
| `Remote directory exists and is not a git clone; ownership could not be verified` or `Cannot verify ownership of the existing Hosted App` | The host directory is not provably this app's. | Report the path and stop; the directory stays untouched. |
| `Automatic Git deployments are on, so every push would also build` | The Vercel repository was not prepared. | Run **Disable automatic deployments** in the Factory Dashboard, then deploy the commit again. |
| Vercel deployment state `ERROR` or `CANCELED` | The Vercel build failed or was cancelled. | Report the deployment error and commit, fix the build, and deploy the commit again. |
| Vercel deployment `READY` but `/api/health` is degraded | Runtime configuration or migrations are incomplete. | Read the named check; provision the resource or apply migrations, then refresh deployment evidence. |

## Boundaries

- Run the factory CLI where it is installed. When a command cannot run where you are, hand the operator the exact command instead of installing tools or copying credentials onto the Factory Host.
- The operator confirms the exact adoption text in the Factory Dashboard or through the guided `adopt-project` skill, so the confirmation is their own, even when they ask you not to stop.
- A deploy comes from the pushed repository with `--repo`; there is no folder deploy.
- `projects verify` records the commit it checked and, for a Factory Host deploy, passes that exact commit to `deploy-app --commit`. Never redeploy a different branch head and call it verified.
- Ask the operator with [`detailed-questions`](../detailed-questions/SKILL.md), which owns the question channel and format.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the failing command and its error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate, such as "Project sandboxes are refused" or an unconfirmed adoption, is not a bug.
