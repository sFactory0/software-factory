---
name: create-project
description: Create a new Software Factory application as a registered GitHub Factory Project with a working Local Environment preview; confirm features first and use scaffold-only mode when requested.
---

# Create a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status` before starting. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Use this skill when the operator asks to create an application.

- By default, create and register a private GitHub repository, then run the Local Environment and open its preview.
- If the operator explicitly wants files only, scaffold locally without `--github`.
- This skill uses the current environment and never launches a Development Sandbox.
- See the [Factory Project workflow guide](https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md) for the lifecycle map.
- The CLI is authoritative for flags; run `create-app --help` when you need them.
- Do not use its `--deploy` shortcut here: the guided hosting path is `deploy-project`, which includes `projects verify`.

## Steps

1. **Read the description.** Ask for a short description and any features already known. Do not infer approval from the description.
2. **Check prerequisites before writing files.**
   - The registered default needs GitHub access (`GH_TOKEN`, the factory-root `.env`, saved Factory Settings, or `gh auth login`), a repository owner, and Git author name/email.
   - If the confirmed features include a local database, check Docker too; in a Development Sandbox use a VM Sandbox.
   - Name missing prerequisites and the action that supplies them. Never request credential values in chat.
3. **Recommend, then confirm.** Present the template features, repository choice, and each cloud resource with a one-line reason. Use this mapping:
   - phone app, Expo or React Native → `--mobile-app`;
   - data, persistence, content or records → database (`--db`, enabled by default);
   - accounts or login → auth (`--auth`, enabled by default with database);
   - uploads or media → offer `--provision-s3` as a bucket only; the App Scaffolder does not integrate storage code;
   - new registered Factory Project → `--github` (default; repository is private unless public visibility is explicitly chosen);
   - staging resources → offer `--provision-db` and `--provision-s3` separately and use them only after explicit confirmation;
   - files without GitHub registration → omit `--github` only when the operator asks for scaffold-only.

   Then:
   - Ask the operator to confirm or change the feature and resource list with [`detailed-questions`](../detailed-questions/SKILL.md), which owns the question channel and format.
   - `--no-db` disables the default database and auth; auth requires the database.
   - Never create cloud resources based on inferred need.
4. **Scaffold and register.** Run `create-app <name> --github -y` with the confirmed feature options.
   - Keep staging provisioning and deployment out of this call so an unavailable remote resource does not prevent local preview.
   - A successful `--github` run pushes the starter and registers the Factory Project.
   - For an explicitly requested local-only scaffold, omit `--github` and explain that no Factory Project exists yet.
   - If creation fails after the scaffold was committed (for example GitHub repository creation or the first push fails), fix the cause and run `create-app <name> --github --resume -y`. It verifies and reuses the committed checkout, then repeats only the push and registration. It never regenerates or commits project files, so commit or discard any uncommitted changes first.
5. **Start the Local Environment and preview.** Invoke `run-app` from the generated checkout.
   - It follows the feature-aware `README.md`, starts local PostgreSQL and migrations when selected, respects the allocated port, and opens the T3 Code preview.
   - If that skill is unavailable, follow the README commands in order.
   - When Docker is unavailable or startup fails, report the exact missing service or command and the remaining step; do not claim the preview works.
6. **Provision confirmed staging resources.** Only after the operator confirms staging resources, run `modal-sandbox projects provision <repo> <features...>` or the exact command returned by the Factory Project workflow.
   - Staging auth requires its database resource, so confirm the database before provisioning it. The Local Environment can use its local database without staging resources.
   - Provisioning uses the Project API; the Resource Plane admin token remains on the Factory Host.
   - Staging sign-up is open by default (`SIGNUP_OPEN=true`) under ADR 0178. Offer closed sign-up using `--no-signup-open` and an allowlist, then follow the operator's choice.
7. **Report the result** as [Report the result](#report-the-result) lists. If staging verification or hosting was requested, continue with `deploy-project`; do not mark features verified because scaffolding or provisioning succeeded.

## Report the result

Report these separately, never as one success claim:

- **Project:** the repository URL (or mark it scaffold-only), the selected Factory Features, and the preview URL and health.
- **Local checks:** the exact commands and results, including skipped checks and why.
- **Provisioning:** resources created or already existing, and the `staging.env` key names written.
- **Deployment health:** the URL and `/api/health` result, or `not deployed`.
- **Recorded features:** read them back with `modal-sandbox projects status <repo>`; scaffolding or provisioning alone records nothing.
- **Remaining work:** the exact next command and where it runs. Include any retry receipt printed.

## Boundaries

- The App Template blueprint is `app-template/`; sandboxes receive `/opt/app-template`.
- The project sandbox never holds the Resource Plane admin token, the Staging Key or `staging.env`; never ask for them or pull them for project code.
- Staging Credentials are stored as ciphertext in the Factory Host Project Store. Local development uses `.env` and local services.
- Cloud operations run in sequence. After a failure:
  - inspect what completed and use the printed continuation command;
  - do not rerun scaffolding with `--force` as a recovery step;
  - do not delete resources without operator approval;
  - for a failed push or registration, `--resume` continues the committed scaffold without rewriting it.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the command and error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate is not a bug.
