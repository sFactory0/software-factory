---
name: deploy-project
description: Deploy a Factory Project to the Factory Host (live on a subdomain) when the operator asks to put it online, launch it, or deploy it; covers where to run it, the operator's approvals, `projects verify`, and the known failures.
---

# Deploy a Factory Project to the Factory Host

**Instruction contract: 1.** Run `modal-sandbox projects status <repo> --dir .` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

The deploy is `modal-sandbox projects verify <repo> [feature...]`. It installs, typechecks and builds the pushed default branch, deploys it from GitHub to its subdomain, reads `/api/health`, and records the verified features. For the options and what each stage does, read `docs/guides/connecting-projects.md` (verify section) and `docs/guides/applications.md` (deploying); this skill holds the order and the gotchas.

## Where you run it

- In a sandbox launched for the factory repository (`echo $FACTORY_REPOSITORY_SANDBOX` prints `1`), on the operator's machine, or on the Factory Host: run the steps yourself. The sandbox already holds the deploy credentials; the Factory Host needs nothing installed or copied.
- In a project sandbox: do steps 1 to 4, then give the operator the exact step 5 command and stop. A project sandbox holds no deploy credentials by design.
- A factory-repository sandbox launched before the marker existed has no marker; the operator relaunches it from outside.

## Steps

1. **Push.** The default branch on GitHub holds the commit to deploy and `modal-sandbox projects sync <repo> --check --dir <checkout>` is clean. A package the project pins must be a released tarball, never a locally packed one: the deploy builds from GitHub.
2. **Connect and detect.** `modal-sandbox projects connect <repo>`, then `detect <repo>`. A repository that still needs Factory Features follows the `adopt-project` skill first. Done when the operator has confirmed the feature list.
3. **Provision, after the operator approves.** Resources are created only after the operator approves the exact adoption text, either through the Factory Dashboard or the guided `adopt-project` skill. Tell them what the decision will create, then continue with independent work while they answer. Use the Project API through `adopt-project` or the dashboard; provisioning requests from the CLI are routed to the Factory Host. Done when the provision report says `staging.env` was written.
4. **Confirm staging sign-up.** With auth, new staging configuration opens sign-up to any email by default (ADR 0178). Confirm whether the operator wants to keep it open or close it with `--no-signup-open` and an allowlist. If auth is absent, the application has no sign-up gate; explain its public access before deployment and get explicit agreement.
5. **Verify and deploy.** Run `modal-sandbox projects verify <repo> <feature...>`. The deploy pulls the image CI built for the commit and waits for it (up to about 15 minutes). `projects verify` has no `--build-on-host` option. If CI cannot produce an image, report the failing workflow and stop; after it is fixed, rerun verification. Do not claim features are recorded until the gate succeeds. Done when every requested feature shows `recorded` and the report prints the live URL.
6. **Report** the URL, recorded features, staging sign-up policy, and anything you did not verify.

## Report the result

Report local gate results, deployment health, the features actually recorded in the Project Store (read them back with `modal-sandbox projects status <repo>`), skipped stages, any retry receipt, and the next command with where it runs. A live URL without a recorded feature is not a finished deployment.

## When it fails

| What you see | What it means | What to do |
|---|---|---|
| `Project sandboxes are refused` | You are in a project sandbox. | Give the operator the step 5 command. |
| `is encrypted to age1..., but this Staging Key is age1...; they differ` | This sandbox holds an older Staging Key than the Factory Host. | Ask the operator to relaunch the sandbox; the key's public half is in the dashboard under Settings (Host Configuration). |
| `Staging Key is missing` | This is not a factory-repository sandbox, or the key was never set. | Hand the step to the operator. |
| The Resource Plane admin token is rejected | The stored token is stale. | Report it; the operator refreshes credentials in the dashboard. Credentials stay on the machine that already holds them. |
| `No Hosted App image workflow run exists` | The project has no CI workflow for the image yet. | Run `modal-sandbox projects sync <repo>` and push it, then rerun verification. |
| `Hosted App CI image build failed: <url>` | CI could not build the commit. | Report the run URL, fix the workflow or build error, then rerun verification. |
| `Remote directory exists and is not a git clone; ownership could not be verified` or `Cannot verify ownership of the existing Hosted App` | The host directory is not provably this app's. | Report the path and stop; the directory stays untouched. |

## Boundaries

- Run the factory CLI where it is installed. When a command cannot run where you are, hand the operator the exact command instead of installing tools or copying credentials onto the Factory Host.
- The operator answers decisions in the Factory Dashboard or through the guided `adopt-project` skill, so the record shows their own answer, even when they ask you not to stop.
- A deploy comes from the pushed repository with `--repo`; there is no folder deploy.
- Every question to the operator is numbered and titled, with a recommended answer worded so "yes" accepts it.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the failing command and its error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate, such as "Project sandboxes are refused" or an unapproved decision, is not a bug.
