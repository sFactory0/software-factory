---
name: run-org-app
description: Fetch a connected GitHub organization repository and start it locally on localhost:3000, with an optional local auth login.
disable-model-invocation: true
---

# Run Organization App

Fetch a connected **Factory Project** from the configured GitHub organization into a checkout outside `software-factory` and start its development server on `http://localhost:3000`.

When the project has the factory `auth` feature, also create or sign in the configured local development user and leave the T3 preview signed in. Pass `--no-login` after the repository name to skip both (for example, `run-org-app loan-tracker --no-login`).

## 0. Ownership Rules

Decide where a fix belongs before editing anything. Never hand-edit a factory-owned file in the checkout: a later `projects sync` overwrites it, and the change never reaches another project.

| Bucket | Owns | How to change it |
| --- | --- | --- |
| Connected project | `.env.example` (the documented local contract), `README`, application code, project tables and migrations, seed scripts, project-owned glue | Change it in the project repository through the project's own plan/PR process. This skill never edits project code. |
| Factory | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `docker-compose.db.yml`, `pnpm-workspace.yaml`, `apps/web/drizzle.config.ts`, every `@repo/*` package, and Feature Versions | Change it in `software-factory`, release the package or feature, then `modal-sandbox projects sync` or upgrade the feature. |
| Central Config Store | `projects/<repo>/features.yml`, `env/<repo>/default.env` (Local Environment), Staging Credentials | Operator-owned private data. Never commit `.env`, never read Staging Credentials here. |
| This skill | Preflight, environment reconciliation, local login, timing, diagnosis and reporting | Edit `.agents/skills/run-org-app/SKILL.md`. |

The checkout's `.env` is the only local file this skill may write. Keep it untracked and mode `0600`. A workaround (for example, a temporary Compose override) is reported in section 8, never left as a silent project edit.

## 1. Resolve Target, Options and Credentials

Accept `<target-repo>` (bare repository name or `<owner>/<repo>`), an optional branch/ref, an optional destination directory (default `~/<repo>`), and `--no-login` after the repository name. Split `<owner>/<repo>` into `<owner>` and bare `<repo>`; never hardcode an organization or repository name.

1. Resolve `<owner>` from the explicit prefix or `GH_ORG_NAME` (`GH_ORG`, the `software-factory` checkout's `.env`, or `host_config` on a Factory Host).
2. Resolve a GitHub token from `GH_TOKEN`/`GITHUB_TOKEN`, the `software-factory` `.env`, or `gh auth token`.
3. If `AGE_PRIVATE_KEY`/`SOPS_AGE_KEY` is present in the `software-factory` `.env` and unset in the shell, export it for step 4 alongside `GH_ORG_NAME` and the token.
4. Resolve the local login (used only by section 7) from the environment or the factory's `.env`:
   - `RUN_ORG_APP_LOGIN_EMAIL`
   - `RUN_ORG_APP_LOGIN_PASSWORD`
   - `RUN_ORG_APP_LOGIN_NAME` (default `Local User`)
   Never hardcode these values in this skill, and never print the password in the final report.
5. **Gate**: If `<owner>` or a GitHub token cannot be resolved, stop and name the missing setting (`GH_ORG_NAME`, `GH_TOKEN`, or `gh auth login`).

## 2. Require Project Connection and Detect Auth

Verify that `projects/<repo>/features.yml` exists in `<owner>/config` (**Central Config Store**) before cloning or starting anything. Any existing manifest (including `features: {}`) counts as connected. Fail loudly on missing credentials or GitHub errors rather than bypassing the check.

From the `software-factory` root (preferring `.venv/bin/python` when present, else `python3`, keeping tokens out of process arguments):

```bash
SF_OWNER="<owner>" SF_REPO="<repo>" PYTHONPATH=sandboxes python3 -c "
import os
from sandbox.config_store import CentralConfigStore
from sandbox.env_store import resolve_gh_token
from sandbox.projects._manifest import ProjectManifestStore
token = resolve_gh_token()
if not token:
    raise SystemExit('Missing GitHub token')
store = ProjectManifestStore(CentralConfigStore(os.environ['SF_OWNER'], token))
stored, manifest = store.read(os.environ['SF_REPO'])
print('connected' if stored else 'unconnected')
print('auth' if manifest and 'auth' in manifest.features else 'no-auth')
"
```

*(If Python dependencies are unavailable, use `modal-sandbox projects detect "<repo>" --org "<owner>" --json` and check `"connected": true`, or `gh api "repos/<owner>/config/contents/projects/<repo>/features.yml"` distinguishing HTTP `404` from auth or connectivity failures. Treat the project as having auth when the manifest lists `auth`, or when the checkout has `better-auth`/`@repo/auth` in `apps/web/package.json`.)*

- **If unconnected**: stop before cloning and ask the user:
  `Repository '<owner>/<repo>' is not connected to Software Factory. Should we execute connect repository commands?`
  - If the user confirms (`yes`), follow [`connect-project`](../../../sandboxes/shared/skills/connect-project/SKILL.md) (running `modal-sandbox projects ...`, or `.venv/bin/modal-sandbox` / `PYTHONPATH=sandboxes python3 -m sandbox.main projects ...` when not on global `PATH`), honoring its operator-approval and PR/merge gates. Pause at those gates if Adoption/PR work is needed before running; continue to step 3 once connected if no Adoption changes are required.
  - If the user declines (`no`), stop without cloning or modifying anything.

**Done when**: `projects/<repo>/features.yml` is confirmed in `<owner>/config`, and auth presence is known.

## 3. Clone or Cleanly Update Outside `software-factory`

Use `<target>` (`~/<repo>` by default, strictly outside the `software-factory` working tree).

- **If `<target>` does not exist**: clone `<owner>/<repo>` with `gh repo clone "<owner>/<repo>" "<target>"` (adding `-- --branch "<branch>"` when a branch was specified).
- **If `<target>` exists**:
  1. Check `git -C "<target>" remote get-url origin`. If it is not a Git checkout of `<owner>/<repo>`, stop and ask the user before modifying it.
  2. Check `git -C "<target>" status --porcelain`. If uncommitted changes exist, stop and ask the user before switching branches or pulling.
  3. If clean, run `git -C "<target>" fetch origin`, switch to the requested branch (or default branch if omitted), and run `git -C "<target>" pull --ff-only`.

**Done when**: `<target>` holds a clean checkout of `<owner>/<repo>` on the target branch.

## 4. Populate and Reconcile the Local Environment

Pull only non-staging **Local Environment** config from the **Central Config Store** (`default.env` / `env.map` and repo Git authorship — never pass `--name staging.env` or read **Staging Credentials**):

```bash
pull-repo-env --optional -r "<repo>" -o "<owner>" -d "<target>/.env"
```

*(When `pull-repo-env` is not on `PATH`, run `PYTHONPATH="<factory-root>/sandboxes" "<factory-root>/.venv/bin/python" "<factory-root>/sandboxes/scripts/pull_repo_env.py" --optional -r "<repo>" -o "<owner>" -d "<target>/.env"`.)*

If `<target>/.env` still does not exist afterward (for example when no vault bundle or decryption key is available) and `<target>/.env.example` exists, copy `<target>/.env.example` to `<target>/.env` (`chmod 600`). Keep any pre-existing `<target>/.env` intact when `pull-repo-env` makes no changes.

Then reconcile local-only defaults without overwriting the pulled values:

1. Append a key from `<target>/.env.example` only when it is absent from `.env`, its example value is non-empty, and its name is not secret-like (`SECRET`, `TOKEN`, `PASSWORD`, `PRIVATE`, `CREDENTIAL`, `SALT`, `API_KEY`, `ACCESS_KEY`, or a standalone `KEY`). This fills `NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports and similar local defaults; it never copies a placeholder secret. Do this with Python, preserve existing lines exactly, and keep the file mode `0600`.
2. If the project has auth and `--no-login` was not passed:
   - Read `RUN_ORG_APP_LOGIN_EMAIL`. If it is unset, skip section 7 and record that local login was not configured.
   - Append that email to `SIGNUP_ALLOWLIST` in `.env` when absent (case-insensitive), preserving every existing entry. If the key is absent, add `SIGNUP_ALLOWLIST=<email>`.
   - Do this before starting the server: the auth package reads the allowlist on each sign-up, but the app process reads `.env` only at startup.
3. Never write a secret into a tracked file. If an example key is missing from `.env` and is secret-like, leave it for the vault or the app's documented development fallback.

**Done when**: `<target>` has its local `.env` ready, it contains no **Staging Credentials**, missing safe defaults are filled, and the configured login email is allowed to sign up locally.

## 5. Install Dependencies and Start Local Backing Services

1. Inspect `<target>` (`package.json`, lockfiles, `pyproject.toml`) and install dependencies with the matching tool (`pnpm install` for `pnpm-lock.yaml`, else `npm`/`yarn`/`bun`/`uv`/`pip`).
2. Check if `<target>` defines `docker-compose.db.yml` or `docker-compose.storage.yml` **and** `<target>/.env` uses localhost service URLs (or leaves `DATABASE_URL` unset). Skip database Compose startup when `.env` already specifies a non-localhost `DATABASE_URL`.
3. When local Compose services apply:
   - Probe Docker with `docker info >/dev/null 2>&1`.
   - **If Docker is available**:
     - Reconcile the local database before starting it. The factory-owned `docker-compose.db.yml` may hardcode `postgres`/`postgres`/`app`, or it may read `${POSTGRES_*:-default}`; resolve the credentials Compose will actually use (from `.env` or its defaults) and compare them with the pulled `DATABASE_URL`.
     - If they match, do not override. If they differ, write a temporary override at `/tmp/run-org-app-<repo>-db.override.yml` (mode `0600`) that sets `POSTGRES_USER`, `POSTGRES_PASSWORD` and `POSTGRES_DB` from the URL (URL-decode them) and makes the healthcheck use the same user and database. Start Compose with the override after `docker-compose.db.yml`. This is a local workaround; record it for section 8 and recommend the factory fix instead of editing the checkout.
     - If `POSTGRES_*` values in `.env` conflict with `DATABASE_URL`, stop and ask instead of guessing.
     - Start the applicable Compose files (`docker compose -f docker-compose.db.yml [-f docker-compose.storage.yml] [-f /tmp/run-org-app-<repo>-db.override.yml] up -d --wait`), then run the repository's migration command when defined (e.g. `pnpm --filter ./apps/web db:migrate` or `pnpm run db:migrate`).
   - **If Docker is unavailable** (such as a **Standard Sandbox** or a stopped local Docker daemon): warn clearly that local Docker services and migrations were skipped, and proceed to attempt starting the dev server (which in `app-template` starts degraded).

**Done when**: Dependencies are installed and any available local backing services and migrations have finished (or been warned and skipped due to missing Docker).

## 6. Check Port `3000` and Start the Dev Server

1. **Port `3000` check**: Inspect listeners on TCP port `3000` (`ss -ltnp 'sport = :3000'` or `lsof -nP -iTCP:3000 -sTCP:LISTEN`).
   - If this `<repo>`'s own dev server is already listening and responding cleanly on `http://localhost:3000`, reuse it (restart only if unhealthy or stale, and restart when section 4 changed `.env` in a way the running process needs).
   - If an unrelated process holds port `3000`, **stop and ask the user** whether to terminate that listener or run on another port; leave unrelated listeners running and keep port `3000` unless the user agrees otherwise.
2. **Start in development mode on port `3000`**:
   - Inspect `package.json` (`scripts.dev`, `apps/web/package.json`) or Python/web entrypoints and start the dev server pinned to port `3000` via environment (`PORT=3000 HOSTNAME=0.0.0.0`) or CLI flags (`--port 3000` / `-p 3000`), without editing tracked repository files. For `app-template` repositories, run `pnpm run dev`.
   - Launch in the background, capture output in `/tmp/run-org-app-<repo>.log`, and record its PID.
3. **Verify readiness**:
   - Poll `http://localhost:3000` until it returns an HTTP response (and probe `http://localhost:3000/api/health` when present, reporting degraded status transparently if Docker DB was skipped). If startup fails or exits early, inspect `/tmp/run-org-app-<repo>.log` and report the error.
4. Record the elapsed seconds for install, Compose start, migrations, server ready and first HTTP response. These feed section 8.

**Done when**: The dev server answers on `http://localhost:3000`, or the failure is reported with its log tail.

## 7. Local Auth Login (Skip With `--no-login`)

Run this only when the project has auth, `--no-login` was not passed, the app is localhost, and section 1 found an email and password.

1. Ensure the user exists and the session works through the app's own Better Auth API. Run the factory helper, passing the password through the environment rather than `argv`:

   ```bash
   set -a; . "<factory-root>/.env"; set +a
   PYTHONPATH="<factory-root>/sandboxes" python3 "<factory-root>/sandboxes/scripts/local_dev_login.py" \
     --url "http://localhost:3000" --email "$RUN_ORG_APP_LOGIN_EMAIL" --name "${RUN_ORG_APP_LOGIN_NAME:-Local User}"
   ```

   It signs in first, creates the user only when missing, verifies `/api/auth/get-session`, and refuses non-localhost origins. Exit `2` means sign-up is closed or configuration is missing; exit `3` means the user exists with a different password.
2. If T3 `preview_*` tools are available, open `http://localhost:3000` with `preview_open` (`target: {kind: "environment-port", port: 3000}`), then sign the preview browser in with the same credentials:
   - Use `preview_evaluate` to `POST` JSON to `/api/auth/sign-in/email` with `credentials: "include"`; the browser stores the `Set-Cookie` session.
   - Reload or navigate the tab to `/` so the app's session hook sees the cookie. Verify the page shows the signed-in app (or `GET /api/auth/get-session` returns a user).
   - If the preview tools are unavailable, report that the user is ready and the operator can sign in with the configured credentials. Do not write the password into the report or a tracked file.
3. If login fails, leave the app running, report the exact classification from section 8, and do not retry with a different password silently.

**Done when**: The configured local user is authenticated, or the preview/login limitation is reported with the next action.

## 8. Diagnose Slow Starts and Report Ownership

A start is **slow or troubled** when any of these is true, or whenever a fallback/workaround was needed:

- dependency install takes more than 5 minutes cold or 2 minutes warm;
- Compose image pull/start takes more than 5 minutes;
- migrations or seed takes more than 2 minutes;
- the server is not HTTP-ready within 120 seconds;
- the first page compiles for more than 60 seconds after ready;
- `.env` reconciliation, a Compose override, a port change, a retry, a closed sign-up, or a login failure occurred.

Always end the run with a short **Run report**: target, URL, health, login status, timings, workarounds, and this table. If no signal fired, write `No project or skill change suggested`.

| Signal | Belongs to | Suggested update |
| --- | --- | --- |
| Missing safe local key (`NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports) | Central Config Store / local `.env`; this skill | Update `env/<repo>/default.env` if the value is project knowledge; otherwise keep the skill's reconciliation. Add a missing **project-owned** key to the project's `.env.example`. |
| `DATABASE_URL` user/password/database differs from the local Compose file | Factory payload + this skill | Factory: make `docker-compose.db.yml` use `${POSTGRES_*:-default}` and release/sync the database feature. If another factory change is already editing that payload (for example a container-name or port fix), fold this into that change instead of opening a parallel edit. Skill: keep the temporary override until the synced payload arrives. Never edit the checkout's Compose file. |
| Sign-up closed even after the allowlist was set | Connected project / factory auth feature | Check that the app reads `SIGNUP_ALLOWLIST`; add the email to the project's documented `.env.example` if it belongs there. Do not weaken auth in code. |
| Auth route missing or the project has no auth feature | Connected project or factory auth package | Confirm the `auth` feature is recorded and the route is present. This is not a skill-only fix. |
| Application compile/type/runtime error | Connected project | Fix the project code through its normal plan/PR process. |
| A factory-owned file is wrong or stale | Factory | Change `software-factory`, release the package/feature, then `modal-sandbox projects sync` or upgrade. Do not hand-edit the checkout. |
| Cold download, image pull, first Turbopack compile | None | Report the duration only; retry once warm before proposing a change. |
| Port conflict or Docker daemon stopped | Operator / environment | Ask before killing an unrelated listener; do not change code. |
| The same manual step was needed twice | This skill | Add a deterministic preflight to this file. |

When a signal belongs to the connected project, state the exact file and change, but do not make it in this run. When it belongs to the factory, state the package/payload and the release/sync step. When it belongs to this skill, state the preflight that should be added. This is how the next run gets faster without violating the project's ownership boundary.

**Done when**: The final report names every slow/troubled signal and its owner, or says that no project or skill change is suggested.
