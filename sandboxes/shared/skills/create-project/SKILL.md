---
name: create-project
description: Create a new Software Factory application from the App Template with a working Local Environment preview; confirm starter options first and use scaffold-only mode when requested.
---

# Create a Project

Use this skill when the operator asks to create an application.

- By default, scaffold the application and push it to a new private GitHub repository, then run the Local Environment and open its preview.
- If the operator explicitly wants files only, scaffold locally without `--github`.
- This skill uses the current environment and never launches a Development Sandbox.
- See the [project workflow guide](https://github.com/YoungMahesh/software-factory/blob/main/docs/guides/project-workflows.md) for the lifecycle map.
- The CLI is authoritative for flags; run `create-app --help` when you need them.
- Every generated file is project-owned: the application owns its source, glue, compose, Dockerfile, workspace and skill files. Do not use `--deploy` here; the hosting path is `deploy-project`.

## Steps

1. **Read the description.** Ask for a short description and any starter options already known. Do not infer approval from the description.
2. **Check prerequisites before writing files.**
   - The `--github` default needs GitHub access (`GH_TOKEN`, the factory-root `.env`, saved Factory Settings, or `gh auth login`), a repository owner, and Git author name/email.
   - If the confirmed starter includes a database, check Docker too; in a Development Sandbox use a VM Sandbox.
   - Name missing prerequisites and the action that supplies them. Never request credential values in chat.
3. **Recommend, then confirm.** Present the starter options and repository choice with a one-line reason. Use this mapping:
   - phone app, Expo or React Native → `--mobile-app`;
   - data, persistence, content or records → database starter (`--db`, enabled by default);
   - accounts or login → auth starter (`--auth`, enabled by default with database);
   - agent skills and docs → `--skills` (enabled by default);
   - new GitHub repository → `--github` (default; repository is private unless `--public` is explicitly chosen);
   - files without GitHub repository creation → omit `--github` only when the operator asks for scaffold-only.

   Then:
   - Ask the operator to confirm or change the starter option list with [`detailed-questions`](../detailed-questions/SKILL.md), which owns the question channel and format.
   - `--no-db` disables the database and auth starters; auth requires the database.
   - Never create cloud resources based on inferred need.
4. **Scaffold and optionally push.** Run `create-app <name> --github -y` with the confirmed options.
   - A successful `--github` run creates or pushes the GitHub repository with the initial commit.
   - For an explicitly requested local-only scaffold, omit `--github`.
   - If creation fails after the scaffold was committed (for example GitHub repository creation or the first push fails), fix the cause and run `create-app <name> --github --resume -y`. It reuses the committed checkout and repeats only the push. It never regenerates or commits project files, so commit or discard any uncommitted changes first.
5. **Start the Local Environment and preview.** Invoke `run-app` from the generated checkout.
   - It follows the project `README.md`, starts local PostgreSQL and migrations when selected, respects the allocated port, and opens the T3 Code preview.
   - If that skill is unavailable, follow the README commands in order.
   - When Docker is unavailable or startup fails, report the exact missing service or command and the remaining step; do not claim the preview works.
6. **Report the result** as [Report the result](#report-the-result) lists. If hosting was requested, continue with `deploy-project`; do not claim a deployment that did not happen.

## Report the result

Report these separately, never as one success claim:

- **Project:** the repository URL (or mark it scaffold-only), the selected starter options, and the preview URL and health.
- **Local checks:** the exact commands and results, including skipped checks and why.
- **Environment:** whether local services were started and migrations applied.
- **Deployment health:** the URL and `/api/health` result, or `not deployed`.
- **Remaining work:** the exact next command and where it runs.

## Boundaries

- The App Template blueprint is `app-template/`; sandboxes receive `/opt/app-template`.
- A non-admin project sandbox never holds the Resource Plane admin token, the Staging Key or `staging.env`; never ask for them or pull them for project code.
- Repository environment records are private data on the Factory Host. Local development uses untracked `.env` and local services; use `push-repo-env`/`pull-repo-env` for repository environments.
- Cloud operations run in sequence. After a failure:
  - inspect what completed and use the printed continuation command;
  - do not rerun scaffolding with `--force` as a recovery step;
  - do not delete resources without operator approval;
  - for a failed push, `--resume` continues the committed scaffold without rewriting it.

## Report a Problem

When a step fails where it should not, follow [`report-bug`](../report-bug/SKILL.md): name the command and error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate is not a bug.
