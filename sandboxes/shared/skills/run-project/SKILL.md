---
name: run-project
description: Run a connected Factory Project's Local Environment inside a running sandbox on port 3000 or an allocated preview port, with an optional local auth login.
disable-model-invocation: true
---

# Run a Factory Project

**Instruction contract: 1.** Run `modal-sandbox projects status <repo>` before preparing the checkout. If it reports incompatible instructions, use the refresh action it prints; if it reports a fact as unknown, do not guess it.

Run a **Factory Project** from the configured GitHub organization in a checkout outside `software-factory` and start its development server inside the sandbox where this skill is invoked. Use port 3000 by default, or pass `--port <port>` when the workspace has an allocated preview port.

Local login:

- When the project has the factory `auth` feature and the Factory Test User is enabled, also provision that local development user on the running app and sign the sandbox's local session in as it (ADR 0234).
- The identity is read from the Factory Host at run time, never from the environment.
- An unreachable Factory Host skips login without blocking the app.
- Pass `--no-login` after the repository name to skip login (for example, `run-project loan-tracker --no-login`).

```mermaid
flowchart TD
  G{"0 Running sandbox, not factory-repository?"} -->|"no"| S["Stop"]
  G -->|"yes"| R{"1 Owner and GitHub token resolved?"}
  R -->|"no"| S
  R -->|"yes"| C{"2 Factory Project connected?"}
  C -->|"no"| Q{"Operator accepts adopt-project?"}
  Q -->|"no"| S
  Q -->|"yes"| A["Follow adopt-project and its gates"]
  A -->|"no adoption changes needed before running"| K["3 Clone or update checkout"]
  C -->|"yes"| K
  K --> E["4 Local .env"]
  E --> D["5 Dependencies, local services, migrations"]
  D --> P["6 Port check, dev server"]
  P --> L{"7 Login applies?"}
  L -->|"yes"| H["Sign in through local-dev-login"]
  L -->|"no"| O["8 Run report"]
  H --> O
```

## 0. Sandbox Gates and Ownership Rules

This skill never launches a sandbox. It runs only where this file is already installed.

1. **Inside a running sandbox.** Confirm `SANDBOX_NAME` is set. If it is not, stop and say: "`run-project` runs inside a running Development Sandbox. Select or launch a Standalone Sandbox in the Factory Dashboard, then invoke it there. This skill never launches one."
2. **Not a factory-repository sandbox.** If `FACTORY_REPOSITORY_SANDBOX=1`, refuse and say: "This is a factory-repository sandbox. Project code would run beside the Staging Key, the Resource Plane admin token and the Factory Host SSH key. Use a Standalone Sandbox instead."

Decide where a fix belongs before editing anything. Never hand-edit a factory-owned file in the checkout: a later `projects sync` overwrites it, and the change never reaches another project.

| Bucket | Owns | How to change it |
| --- | --- | --- |
| Connected project | `.env.example` (the documented local contract), `README`, application code, project tables and migrations, seed scripts, project-owned glue | Change it in the project repository through the project's own plan/PR process. This skill never edits project code. |
| Factory | `Dockerfile`, `.dockerignore`, `docker-compose.yml`, `docker-compose.db.yml`, `pnpm-workspace.yaml`, `apps/web/drizzle.config.ts`, every `@repo/*` package, and Feature Versions | Change it in `software-factory`, release the package or feature, then `modal-sandbox projects sync` or upgrade the feature. |
| Project Store | `projects/<repo>/features.yml`, `env/<repo>/default.env` (Local Environment), and `env/<repo>/staging.env` (Staging Credentials) | Operator-owned private data on the Factory Host. Read the manifest through the Project API; pull only `default.env` here. Never commit `.env` and never read Staging Credentials. |
| This skill | Sandbox gates, environment reconciliation, local login, timing, diagnosis and reporting | Edit the files in `sandboxes/shared/skills/run-project/`. |

- The checkout's `.env` is the only file in the checkout this skill may write; its logs and temporary overrides go under `/tmp`. Keep `.env` untracked and mode `0600`.
- A workaround (for example, a temporary Compose override) is reported in section 8, never left as a silent project edit.

## 1. Resolve Target, Options and Credentials

Accepted arguments:

- `<target-repo>`: a bare repository name or `<owner>/<repo>`. Split `<owner>/<repo>` into `<owner>` and bare `<repo>`; never hardcode an organization or repository name.
- An optional branch/ref.
- An optional destination directory (default `~/<repo>`).
- `--port <port>` (default `3000`).
- `--no-login` after the repository name.

Then:

1. Resolve `<owner>` from the explicit prefix or `GH_ORG_NAME`.
2. Resolve a GitHub token from `GH_TOKEN`/`GITHUB_TOKEN` or `gh auth token`.
3. Do not resolve or print the default age key here. `pull-repo-env` reads the sandbox's own bundle through the Factory API when the sandbox holds no age key (ADR 0208). If that pull fails, the skill falls back to `.env.example` as section 4 describes.
4. Check the sandbox's Factory API credential, used only by sections 4 and 7: `FACTORY_API_URL` and `FACTORY_API_TOKEN`.
   - Do not read a login value here. `local-dev-login` fetches the Factory Test User from the Factory Host at run time (`GET /api/factory-test-user`, ADR 0234), so an edit in Factory Settings applies to the next run, and no login value is copied into the environment or this report.
   - If either variable is unset, login is skipped and recorded in section 8; the app still starts.
5. **Gate**: If `<owner>` or a GitHub token cannot be resolved, stop and name the missing setting (`GH_ORG_NAME`, `GH_TOKEN`, or `gh auth login`).

## 2. Require a Factory Project and Detect Auth

Before cloning or starting anything, confirm the repository is a Factory Project through the Project Store, not through a file in its repository.

```bash
modal-sandbox projects detect "<repo>" --org "<owner>" --json
```

- Read `"connected": true`. Any registered project, including one with an empty Project Feature Manifest, counts.
- Treat the project as having auth when an entry in `adopted` has `feature` equal to `auth`.
- If the command is unavailable, read the same store with the [Python fallback](store-fallback.md), keeping tokens out of process arguments.

**If unconnected**: stop before cloning and ask with [`detailed-questions`](../detailed-questions/SKILL.md):

`Q1 — Register <owner>/<repo> as a Factory Project? I recommend yes: the repository stays outside the factory until it is adopted. Shall we run adopt-project now?`

- If the operator accepts, follow [`adopt-project`](../adopt-project/SKILL.md), honoring its operator-approval and PR/merge gates. Continue to step 3 only when no adoption changes are needed before running.
- If the operator declines, stop without cloning or modifying anything.

**Done when**: the Project Store reports the repository connected, and auth presence is known.

## 3. Clone or Cleanly Update Outside `software-factory`

Use `<target>` (`~/<repo>` by default, strictly outside any `software-factory` checkout).

- **If `<target>` does not exist**: clone `<owner>/<repo>` with `gh repo clone "<owner>/<repo>" "<target>"` (adding `-- --branch "<branch>"` when a branch was specified).
- **If `<target>` exists**:
  1. Check `git -C "<target>" remote get-url origin`. If it is not a Git checkout of `<owner>/<repo>`, stop and ask the user before modifying it.
  2. Check `git -C "<target>" status --porcelain`. If uncommitted changes exist, stop and ask the user before switching branches or pulling.
  3. If clean, run `git -C "<target>" fetch origin`, switch to the requested branch (or default branch if omitted), and run `git -C "<target>" pull --ff-only`.

**Done when**: `<target>` holds a clean checkout of `<owner>/<repo>` on the target branch.

## 4. Populate and Reconcile the Local Environment

Pull only non-staging **Local Environment** config from the **Project Store** (`default.env` / `env.map` and repo Git authorship — never pass `--name staging.env` or read **Staging Credentials**):

```bash
pull-repo-env --optional -r "<repo>" -o "<owner>" -d "<target>/.env"
```

- When `pull-repo-env` is not on `PATH`, run `python3 -m scripts.pull_repo_env --optional -r "<repo>" -o "<owner>" -d "<target>/.env"` from the factory checkout. When no checkout exists, the installed command is required.
- If `<target>/.env` still does not exist afterward (for example when no environment record or decryption key is available) and `<target>/.env.example` exists, copy `<target>/.env.example` to `<target>/.env` (`chmod 600`).
- Keep any pre-existing `<target>/.env` intact when `pull-repo-env` makes no changes.

Then reconcile local-only defaults without overwriting the pulled values:

1. Append a key from `<target>/.env.example` only when all of these hold:
   - it is absent from `.env`;
   - its example value is non-empty;
   - its name is not secret-like (`SECRET`, `TOKEN`, `PASSWORD`, `PRIVATE`, `CREDENTIAL`, `SALT`, `API_KEY`, `ACCESS_KEY`, or a standalone `KEY`).

   This fills `NEXT_PUBLIC_APP_URL`, `SIGNUP_ALLOWLIST`, ports and similar local defaults; it never copies a placeholder secret. Do this with Python, preserve existing lines exactly, and keep the file mode `0600`.
2. If the selected port differs from `3000` and `NEXT_PUBLIC_APP_URL` is the generated `http://localhost:3000`, update only that local URL in `.env` to `http://localhost:<port>`. Preserve non-local URLs and every other value.
3. If the project has auth and `--no-login` was not passed, run `local-dev-login --prepare-env "<target>/.env"` before starting the server, because the app process reads `.env` only at startup.
   - It fetches the Factory Test User from the Factory Host and appends its email to `SIGNUP_ALLOWLIST` in `.env` when absent (case-insensitive), keeping every other line and mode `0600`. It prints no password.
   - A project on auth 1.2.0 or later provisions through the ensure capability and does not need the entry; it keeps the sign-up fallback working until that release.
   - Exit `4` means login is skipped and the reason is printed: record it, skip section 7, and continue.
   - If the helper is absent, record that login was not possible and do not install it.
4. Never write a secret into a tracked file. If an example key is missing from `.env` and is secret-like, leave it for the store or the app's documented development fallback.

**Done when**:

- `<target>` has its local `.env` ready;
- it contains no **Staging Credentials**;
- missing safe defaults are filled;
- when login applies, the Factory Test User's email is allowed to sign up locally or login is recorded as skipped.

## 5. Install Dependencies and Start Local Backing Services

1. Inspect `<target>` (`package.json`, lockfiles, `pyproject.toml`) and install dependencies with the matching tool (`pnpm install` for `pnpm-lock.yaml`, else `npm`/`yarn`/`bun`/`uv`/`pip`).
2. Local Compose services apply when `<target>` defines `docker-compose.db.yml` or `docker-compose.storage.yml` **and** `<target>/.env` uses localhost service URLs (or leaves `DATABASE_URL` unset). Skip database Compose startup when `.env` already specifies a non-localhost `DATABASE_URL`.
3. When they apply, probe Docker with `docker info >/dev/null 2>&1`:
   - **If Docker is available**: before starting anything, read and follow [local database](local-database.md) to reconcile credentials, start Compose and run migrations.
     - If `POSTGRES_*` values in `.env` conflict with `DATABASE_URL`, stop and ask instead of guessing.
     - Never edit the checkout's Compose file. Change Compose settings only through the temporary override, record it for section 8, and recommend the factory fix.
   - **If Docker is unavailable** (such as a **Standard Sandbox** or a stopped local Docker daemon): warn clearly that local Docker services and migrations were skipped, and proceed to attempt starting the dev server (which in `app-template` starts degraded).

**Done when**: Dependencies are installed and any available local backing services and migrations have finished (or been warned and skipped due to missing Docker).

## 6. Check the Preview Port and Start the Dev Server

1. **Port check**: Inspect listeners on the selected TCP port (`ss -ltnp 'sport = :<port>'` or the equivalent `lsof` query).
   - If this `<repo>`'s own dev server is already listening and responding cleanly on `http://localhost:<port>`, reuse it. Restart only if unhealthy or stale, and restart when section 4 changed `.env` in a way the running process needs.
   - If an unrelated process holds the selected port, **stop and ask the user** whether to terminate that listener or use another port; leave unrelated listeners running.
2. **Start in development mode on the selected port**:
   - Inspect `package.json` (`scripts.dev`, `apps/web/package.json`) or Python/web entrypoints and start the dev server on `<port>` via environment (`PORT=<port> HOSTNAME=0.0.0.0`) or CLI flags (`--port <port>` / `-p <port>`), without editing tracked repository files. For `app-template` repositories, run `PORT=<port> pnpm run dev`.
   - Launch in the background, capture output in `/tmp/run-project-<repo>.log`, and record its PID.
3. **Verify readiness**:
   - Poll `http://localhost:<port>` until it returns an HTTP response. Probe `http://localhost:<port>/api/health` when present, reporting degraded status transparently if Docker DB was skipped.
   - If startup fails or exits early, inspect `/tmp/run-project-<repo>.log` and report the error.
4. Record the elapsed seconds for install, Compose start, migrations, server ready and first HTTP response. These feed section 8.

**Done when**: The dev server answers on `http://localhost:<port>`, or the failure is reported with its log tail.

## 7. Local Auth Login (Skip With `--no-login`)

Run this only when the project has auth, `--no-login` was not passed, the app is localhost, and section 4 did not skip login.

1. Provision and sign in with the installed helper:

   ```bash
   local-dev-login --url "http://localhost:<port>"
   ```

   - [Local login helper](local-login.md) describes what it does and its exit codes.
   - If the command is absent, report that local login was not possible in this sandbox and do not install it.

2. Act on the exit code:
   - `0`: record the login as signed in, with the `ensure` value and the `action` the helper printed.
   - `4`: the app keeps running. Record the skip reason in the report. Do not retry in a loop.
   - `3`: stop and report. Upgrade the project's auth feature to a release with the ensure capability, or delete and recreate that local user in the app database. Do not retry with another password, and never print one.
   - `2`: report the refusal and its message. Section 8 names the next action.
   - `1`: report the exact message, as section 8 describes.

3. The T3 preview is not signed in by this run. The preview tools cannot import the helper's session cookie, and signing the preview in needs the password inside a page script, which this skill never places in a tool call or a report. Report the preview as unsigned, with the next action: the operator opens `http://localhost:<port>` and signs in with the Factory Test User email and the password saved in Factory Settings.

**Done when**: The local session is signed in through the helper, or the skip, mismatch or refusal is reported with its next action.

## 8. Diagnose Slow Starts and Report Ownership

A start is **slow or troubled** when any of these is true, or whenever a fallback/workaround was needed:

- dependency install takes more than 5 minutes cold or 2 minutes warm;
- Compose image pull/start takes more than 5 minutes;
- migrations or seed takes more than 2 minutes;
- the server is not HTTP-ready within 120 seconds;
- the first page compiles for more than 60 seconds after ready;
- `.env` reconciliation, a Compose override, a port change, a retry, a closed sign-up, or a login failure occurred.

Before writing the report, read [signal ownership](signal-ownership.md). Always end the run with a short **Run report**:

- target, URL, health;
- login status (signed in with its `ensure` value, or skipped or failed with its exit code and reason);
- timings and workarounds;
- the signal ownership table. If no signal fired, write `No project or skill change suggested`.

For each fired signal:

- **Connected project**: state the exact file and change, but do not make it in this run. A closed sign-up is never fixed by weakening auth in code.
- **Factory**: state the package/payload and the release/sync step. Do not hand-edit the checkout.
- **This skill**: state the preflight that should be added.
- Do not widen the sandbox credential's scope.

This is how the next run gets faster without violating the project's ownership boundary.

**Done when**: The final report names every slow/troubled signal and its owner, or says that no project or skill change is suggested.

## Report a Problem

When a step fails where it should not, or a workaround was needed, follow [`report-bug`](../report-bug/SKILL.md) before finishing: name the failing command and its error, say who owns the fix, never print a secret value, and never file an issue on your own. A normal gate, such as a refused factory-repository sandbox or an unapproved adoption, is not a bug.
