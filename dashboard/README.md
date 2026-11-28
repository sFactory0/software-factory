# Factory Dashboard

Next.js 16 + React 19 web dashboard and same-origin Basic-Auth BFF proxy for the Factory Backend ([sandboxes/sandbox/web.py](../sandboxes/sandbox/web.py) and [sandboxes/sandbox/function.py](../sandboxes/sandbox/function.py)).

## Pages & BFF Routes

- **`/` (Builder)**: Prompt-first Builder Workspace launcher with Prime Sandbox reuse and refresh (`GET /api/primes`), Repository Catalog picker (`GET /api/github/repos`, `POST /api/github/repos/refresh`), model/provider selection, opt-in `web_app` mode, and Factory Apps refresh (`GET /api/apps`) / deletion (`DELETE /api/apps/{app_id}`).
- **`/sandboxes` (Sandboxes)**: Active sandbox discovery with subsection refresh (`GET /api/sandboxes`), Prime Sandbox badges, live 24-hour lifespan progress bars, per-sandbox accrued Modal costs (`GET /api/sandboxes/costs`, `GET /api/sandboxes/costs?refresh=true`), **T3Code Pairing Links** modal (`GET/POST /api/sandboxes/{id}/t3-links`), SSE streaming launch modal (`POST /api/sandboxes/stream`), terminate, and snapshot capture.
- **`/snapshots` (Snapshots)**: Persistent snapshot registry listing with subsection refresh (`GET /api/snapshots`), snapshot launch modal, and record deletion.
- **`/scratchpad` (Scratchpad)**: **Ideas** (`config/scratchpad/`) with AI-assisted refinement (`POST /api/scratchpad/suggest`) and **Raw** (`config/raw/`) verbatim notes indexed by the Scratchpad Catalog with subsection refresh (`POST /api/scratchpad/notes/refresh`).
- **`/codex-profiles` (Codex Profiles)**: Shared operator Login/Re-login for A/B/C using OpenAI device-code sign-in; follows and syncs with the header Modal Profile (defaulting to the active default Modal Profile when the header filter is `"all"`), adds an inline Modal Profile selector, exposes a manual Refresh (`GET /api/codex-admin`) button, and keeps an isolated testing-volume switch. Shows destination environment, role, saved account metadata, credential presence, owner, and last attempt. Pending attempts survive page navigation, support Cancel, and expire within 15 minutes. Backend reservations exclude sandbox and quota work; failed/cancelled authentication preserves the previous credentials. Administrative APIs use Basic auth under `/api/codex-admin`, separate from the sandbox Bearer status endpoint `/api/codex/profiles`.
- **`/quotas` (Quotas)**: Separate five-hour/weekly provider observations, reset countdowns, errors, last 20 run records, read-only Refresh (`GET /api/quotas`), enable/pause, read-only **Check Quotas**, and **Run Refresher Now**. Codex B is refresher-only; A/C serve sandboxes. Antigravity uses Gemini 4 Hydrogen Low.
- **Header Service Links**: When `APPS_BASE_DOMAIN` is configured, the authenticated shell header links directly to **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`).
- **API Proxy & Health**: `/api/health` provides an unauthenticated container health check (including `apps_base_domain` and `dashboard_commit` metadata for the UI); `/api/[...path]` forwards `GET`, `POST`, and `DELETE` requests to `SANDBOX_CONTROL_PLANE_URL` with Basic Auth and unbuffered SSE pass-through. Next.js middleware enforces Basic Auth against `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` (returning `500` in production if unset).
- **Standalone Deployment Console**: Production deploys from GitHub `main` to `https://<APPS_BASE_DOMAIN>` can be triggered from the standalone **Deployment Dashboard** app ([dashboard-deployer/README.md](../dashboard-deployer/README.md), hosted at `https://deploy.<APPS_BASE_DOMAIN>`).

## Local Development

Install dependencies from the monorepo root:

```bash
pnpm install
```

Ensure `SANDBOX_CONTROL_PLANE_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` are configured in `dashboard/apps/web/.env` (see [dashboard/.env.example](.env.example)) or the environment:

```bash
pnpm --dir dashboard dev
```

Run tests, typechecks, and production build:

```bash
pnpm --dir dashboard test
pnpm --dir dashboard typecheck
pnpm --dir dashboard build
```

## Production Deployment

Deploy the production **Factory Dashboard** and standalone **Deployment Dashboard** from `.env` configuration (`RESOURCE_PLANE_SSH_*`, `APPS_BASE_DOMAIN`, Cloudflare DNS-01 token):

```bash
# Build and deploy production dashboard to /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Build and deploy standalone Deployment Dashboard to /opt/dashboard-deployer (https://deploy.<APPS_BASE_DOMAIN>)
modal-sandbox infra deployer
```

Apex deployment wires `/opt/caddy/conf/sites/apps-wildcard.caddy` to route `https://<APPS_BASE_DOMAIN>` to `sandbox-dashboard-web:3000` while forwarding `/launch`, `/snapshot`, `/health`, and `/api/codex/profiles` directly to the Factory Backend origin, and cleans up any retired `/opt/sandbox-dashboard-staging` stack or route. Each deploy bakes `NEXT_PUBLIC_DASHBOARD_COMMIT` so the UI displays its deployed commit beside the Factory Backend commit badge.


Production deployment also builds and starts `quota-cron`, a VPS scheduler dispatching the authenticated Modal quota webhook every 30 minutes at UTC minute 00/30. Deploy the updated control plane first. The scheduler receives only the control-plane URL and existing Basic credentials; provider secrets stay on Modal. Automatic runs skip 00:00–06:00 IST and paused refreshers; manual runs bypass those two controls. Both enforce the weekly 3% guard, unused-window rule, and duplicate suppression. Fetch failures appear on the Quotas page and prevent dummy messages. B must be signed in and released from any older sandbox before use. Use **Codex Profiles → B → Login** to establish its independent sign-in. Deploy the backend and update CLI launchers together before using profile login so all allocators honor the same reservations.
