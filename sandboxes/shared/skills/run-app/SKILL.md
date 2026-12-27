---
name: run-app
description: Prepare and preview the web app in the current checkout, including its local database and migrations when configured.
---

# Run the current application

Use this skill when the application is already checked out in the current workspace, including a freshly scaffolded app.

- To prepare a separate checkout from GitHub instead, read and follow [`run-project`](../run-project/SKILL.md).
- The current directory stays the source of truth; do not clone over it or discard its changes.

## Start the Local Environment

1. Read the project's `README.md`, `package.json`, `.env.example`, and compose files. Use the project's documented start and migration commands.
2. Choose the preview port: an explicitly allocated or requested port first, then `PORT` if set, otherwise `3000`.
   - Set `PORT=<port>` when running the web command.
   - If auth is configured and `NEXT_PUBLIC_APP_URL` is the generated localhost URL on port 3000, update that untracked `.env` value to the selected port before startup. Preserve non-local URLs and all other values.
   - Keep the configured port when the app is already listening and healthy.
3. For a database-backed project whose `.env` points to local PostgreSQL, check `docker info`.
   - When Docker is available, run `docker compose -f docker-compose.db.yml up -d --wait`, then `pnpm --filter ./apps/web db:migrate` if that script exists.
   - If the project has an additional local storage compose file and its configuration requires it, start it with the database file as documented by the project.
4. If Docker is unavailable and the project needs local PostgreSQL or object storage, stop and report the missing service.
   - Recommend a VM Sandbox, which supports Docker, or a documented non-local database URL the operator already controls.
   - Do not pull or print Staging Credentials to make local startup work.
5. Install dependencies only when the package manager reports they are missing.
   - Do not modify tracked files to make startup work.
   - Start the web app using the repository's documented command, normally `PORT=<port> pnpm dev`.
6. Check that the server responds on `http://localhost:<port>` and inspect `/api/health` when present.
   - Report degraded dependency checks plainly.
   - Open that port in the T3 Code browser and leave the preview there.

## Preserve the workspace

- Reuse a healthy server. If an unrelated process owns the selected port, leave it running and ask before choosing another port or stopping anything.
- Keep `.env` untracked. Do not replace it with `.env.example` when an existing file is present.
- Every file in a generated project is project-owned: application code, migrations, `@repo/*` local workspace packages, the Dockerfile and compose files are edited directly in the repository.
- For a full task to change a project, use `modify-project`; this skill only prepares and previews the current checkout.
