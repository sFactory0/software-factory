---
name: run-org-app
description: Fetch a connected GitHub organization repository and start it locally on localhost:3000.
disable-model-invocation: true
---

# Run Organization App

Fetch a connected **Factory Project** from the configured GitHub organization into a checkout outside `software-factory` and start its development server on `http://localhost:3000`.

## 1. Resolve Target & Credentials

Accept `<target-repo>` (bare repository name or `<owner>/<repo>`), plus an optional branch/ref and destination directory (default `~/<repo>`). Split `<owner>/<repo>` into `<owner>` and bare `<repo>`; never hardcode an organization or repository name.

1. Resolve `<owner>` from the explicit prefix or `GH_ORG_NAME` (`GH_ORG`, the `software-factory` checkout's `.env`, or `host_config` on a Factory Host).
2. Resolve a GitHub token from `GH_TOKEN`/`GITHUB_TOKEN`, the `software-factory` `.env`, or `gh auth token`.
3. If `AGE_PRIVATE_KEY`/`SOPS_AGE_KEY` is present in the `software-factory` `.env` and unset in the shell, export it for step 4 alongside `GH_ORG_NAME` and the token.
4. **Gate**: If `<owner>` or a GitHub token cannot be resolved, stop and name the missing setting (`GH_ORG_NAME`, `GH_TOKEN`, or `gh auth login`).

## 2. Require Project Connection Before Cloning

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
print('connected' if store.read(os.environ['SF_REPO'])[0] else 'unconnected')
"
```

*(If Python dependencies are unavailable, use `modal-sandbox projects detect "<repo>" --org "<owner>" --json` and check `"connected": true`, or `gh api "repos/<owner>/config/contents/projects/<repo>/features.yml"` distinguishing HTTP `404` from auth or connectivity failures.)*

- **If unconnected**: stop before cloning and ask the user:
  `Repository '<owner>/<repo>' is not connected to Software Factory. Should we execute connect repository commands?`
  - If the user confirms (`yes`), follow [`connect-project`](../../../sandboxes/shared/skills/connect-project/SKILL.md) (running `modal-sandbox projects ...`, or `.venv/bin/modal-sandbox` / `PYTHONPATH=sandboxes python3 -m sandbox.main projects ...` when not on global `PATH`), honoring its operator-approval and PR/merge gates. Pause at those gates if Adoption/PR work is needed before running; continue to step 3 once connected if no Adoption changes are required.
  - If the user declines (`no`), stop without cloning or modifying anything.

**Done when**: `projects/<repo>/features.yml` is confirmed in `<owner>/config`.

## 3. Clone or Cleanly Update Outside `software-factory`

Use `<target>` (`~/<repo>` by default, strictly outside the `software-factory` working tree).

- **If `<target>` does not exist**: clone `<owner>/<repo>` with `gh repo clone "<owner>/<repo>" "<target>"` (adding `-- --branch "<branch>"` when a branch was specified).
- **If `<target>` exists**:
  1. Check `git -C "<target>" remote get-url origin`. If it is not a Git checkout of `<owner>/<repo>`, stop and ask the user before modifying it.
  2. Check `git -C "<target>" status --porcelain`. If uncommitted changes exist, stop and ask the user before switching branches or pulling.
  3. If clean, run `git -C "<target>" fetch origin`, switch to the requested branch (or default branch if omitted), and run `git -C "<target>" pull --ff-only`.

**Done when**: `<target>` holds a clean checkout of `<owner>/<repo>` on the target branch.

## 4. Populate Local Environment (Never Staging Credentials)

Pull only non-staging **Local Environment** config from the **Central Config Store** (`default.env` / `env.map` and repo Git authorship — never pass `--name staging.env` or read **Staging Credentials**):

```bash
pull-repo-env --optional -r "<repo>" -o "<owner>" -d "<target>/.env"
```

*(When `pull-repo-env` is not on `PATH`, run `PYTHONPATH="<factory-root>/sandboxes" "<factory-root>/.venv/bin/python" "<factory-root>/sandboxes/scripts/pull_repo_env.py" --optional -r "<repo>" -o "<owner>" -d "<target>/.env"`.)*

If `<target>/.env` still does not exist afterward (for example when no vault bundle or decryption key is available) and `<target>/.env.example` exists, copy `<target>/.env.example` to `<target>/.env` (`chmod 600`). Keep any pre-existing `<target>/.env` intact when `pull-repo-env` makes no changes.

**Done when**: `<target>` has its local `.env` ready (if the repo uses one) and contains no **Staging Credentials**.

## 5. Install Dependencies & Start Local Backing Services

1. Inspect `<target>` (`package.json`, lockfiles, `pyproject.toml`) and install dependencies with the matching tool (`pnpm install` for `pnpm-lock.yaml`, else `npm`/`yarn`/`bun`/`uv`/`pip`).
2. Check if `<target>` defines `docker-compose.db.yml` or `docker-compose.storage.yml` **and** `<target>/.env` uses localhost service URLs (or leaves `DATABASE_URL` unset). Skip database Compose startup when `.env` already specifies a non-localhost `DATABASE_URL`.
3. When local Compose services apply:
   - Probe Docker with `docker info >/dev/null 2>&1`.
   - **If Docker is available**: start the applicable Compose files (`docker compose -f docker-compose.db.yml up -d --wait`, plus `-f docker-compose.storage.yml up -d --wait` if present), then run the repository's migration command when defined (e.g. `pnpm --filter ./apps/web db:migrate` or `pnpm run db:migrate`).
   - **If Docker is unavailable** (such as a **Standard Sandbox** or a stopped local Docker daemon): warn clearly that local Docker services and migrations were skipped, and proceed to attempt starting the dev server (which in `app-template` starts degraded).

**Done when**: Dependencies are installed and any available local backing services and migrations have finished (or been warned and skipped due to missing Docker).

## 6. Check Port `3000`, Start Dev Server, & Open Preview

1. **Port `3000` check**: Inspect listeners on TCP port `3000` (`ss -ltnp 'sport = :3000'` or `lsof -nP -iTCP:3000 -sTCP:LISTEN`).
   - If this `<repo>`'s own dev server is already listening and responding cleanly on `http://localhost:3000`, reuse it (restart only if unhealthy or stale).
   - If an unrelated process holds port `3000`, **stop and ask the user** whether to terminate that listener or run on another port; leave unrelated listeners running and keep port `3000` unless the user agrees otherwise.
2. **Start in development mode on port `3000`**:
   - Inspect `package.json` (`scripts.dev`, `apps/web/package.json`) or Python/web entrypoints and start the dev server pinned to port `3000` via environment (`PORT=3000 HOSTNAME=0.0.0.0`) or CLI flags (`--port 3000` / `-p 3000`), without editing tracked repository files. For `app-template` repositories, run `pnpm run dev`.
   - Launch in the background, capture output in `/tmp/run-org-app-<repo>.log`, and record its PID.
3. **Verify readiness**:
   - Poll `http://localhost:3000` until it returns an HTTP response (and probe `http://localhost:3000/api/health` when present, reporting degraded status transparently if Docker DB was skipped). If startup fails or exits early, inspect `/tmp/run-org-app-<repo>.log` and report the error.
4. **Open preview & summarize**:
   - If T3 `preview_*` tools are available in the session, open `http://localhost:3000` via `preview_open` (`target: {kind: "environment-port", port: 3000}`).
   - Report the checkout directory (`<target>`), branch, backing service status, `http://localhost:3000` (and `/api/health` output if checked), log path, and PID / stop command (`kill <pid>`).
