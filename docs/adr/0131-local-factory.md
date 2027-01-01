# Local Factory

> **Amended by [ADR 0260](0260-serverless-vercel-control-plane.md) (2026-12-31, issue #1176).**

The serverless Vercel control plane replaces the Local Factory's SQLite database with a local PostgreSQL container using the same schema as the VPS PostgreSQL 16 databases; `factory.db` and the SQLite state path retire. The Local Factory remains supported: its generated login, data directory for non-database local state, provider CLI tiers, platforms and in-process timer behavior stand, and the retained Factory Backend and Factory Dashboard images remain for it and other remaining consumers.

**Status**: Accepted; implemented by the Host Configuration migration (S0–S7); **Extended by**: [ADR 0209](0209-installed-local-factory-on-linux.md).

ADR 0209 adds the installed Linux x64 distribution and implements the tunnel option decision 6 deferred. Adds a second way to run the Factory Dashboard and Factory Backend beside the Factory Host of [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md) and [ADR 0111](0111-factory-host-backend-and-sqlite-state.md), and supersedes the `quota-cron` sidecar scheduling of [ADR 0104](0104-quota-refresher-and-vps-cron.md) and [ADR 0127](0127-configurable-quota-refresher-settings.md). The bodies of those ADRs are unchanged.

A user can clone the repository, run `pnpm install` and `pnpm run dev`, and get the whole Factory on their own machine: the Factory Dashboard, the Factory Backend, and a local SQLite database. They configure Modal, GitHub, and provider Sign-ins in the browser and launch Development Sandboxes, which still run on Modal. No `.env` is needed. This is the **Local Factory**; the VPS **Factory Host** stays the way to run the factory always-on with Resources Dashboard, Deployment Dashboard, and Hosted Apps.

## Decisions

1. **`pnpm run dev` starts a Local Factory.** Root `dev` is repointed from the Resource Plane console (`@repo/web`) to a dev runner, a Node script that:
   - requires Python 3.11 or newer, creates a `.venv`, and installs the backend, skipping the install when `pyproject.toml` is unchanged;
   - starts the Factory Backend with `FACTORY_BACKEND_LOCAL=1`, run from `sandboxes/` (or with `--app-dir sandboxes`), bound to `127.0.0.1`, with its state in the data directory;
   - starts `next dev` pointed at that backend, waits for `/health`, and prints the URL and the login.

   The Resource Plane console moves to `pnpm run dev:resources`, and the docs that mention root `dev` are updated.
2. **Generated login, Basic Auth stays on.** The backend refuses to serve any route without `WEB_UI_USERNAME` and `WEB_UI_PASSWORD`. The runner generates a random pair on first run, saves it in the data directory, prints it, and uses it for the browser and the dashboard-to-backend link. `WEB_UI_*` in the environment overrides it. A passwordless localhost server that holds Modal and GitHub tokens would be reachable from any web page the operator visits.
3. **Data directory.** Local state lives in `~/.software-factory/` with 0700 permissions, overridable with `FACTORY_DATA_DIR`. It holds `factory.db`, the generated login, and downloaded tools. It is outside the repository, so it cannot be committed, and git worktrees share it. It replaces `FACTORY_STATE_DB_PATH` and the `~/.modal/factory-state` fallback.
4. **Provider CLI tiers.** The runner reports each tool's state in the Setup Checklist:
   - *Required:* Python 3.11 or newer, Node, and `git`.
   - *Provisioned automatically:* `codex` and `claude-code` as pinned workspace dev dependencies fetched by `pnpm install`, and `sops` as a checksummed per-platform download into the data directory.
   - *Detected, with install guidance:* `antigravity` and `opencode`. Antigravity has only a pinned linux-x64 artifact and the OpenCode installer is unpinned, so their features stay gated until the tool is found.
5. **Platforms.** Linux x64, macOS, and WSL2 are supported for the core. Antigravity is Linux x64 until a pinned macOS artifact exists. Native Windows is not supported.
6. **One accepted degradation.** The in-sandbox `codexprofile` and `claudeprofile` status commands need an HTTPS backend URL, and no status token is minted for `http://127.0.0.1`. They report that pool status needs a public endpoint, and Providers shows a banner saying so. Everything else works against localhost: Sign-in allocation runs in the launcher (`LocalTransport`), the Writing Model settings are read from the local store, and quota refresh needs no callback. A tunnel option can follow later.
7. **In-process Quota Refresher timer, for both modes.** A daemon thread in the backend lifespan, modelled on the T3 Connect worker, wakes every five minutes and claims a run through the same durable "is it due" check the `/api/quotas/refresh` route uses, then starts the run through the existing background dispatcher. This retires the `quota-cron` sidecar, its image build, its Compose service, and the "redeploy the sidecar together" caveat of ADR 0127. A still-running old sidecar is harmless during the switch because the durable claim prevents duplicate runs. In a Local Factory the refresher runs only while the dev server is up.
8. **Deploying a Factory Host stays out of the Local Factory.** The UI does not deploy a VPS, which needs SSH and host-administration credentials ([ADR 0130](0130-host-configuration-in-the-factory-dashboard.md), decision 1). Deploy routes answer "no Factory Host configured". The path from local to a host is: bootstrap the host with the CLI and `.env`, then import the Settings Export and the Credentials Transfer ([ADR 0132](0132-settings-export-and-credentials-transfer.md)).

## Context

Root `pnpm run dev` ran the Resource Plane console, and the Factory Dashboard needs a separate Python backend that `pnpm install` cannot install. The backend returns 500 on every route except `/health` until the login variables are set, binds `0.0.0.0` by default, and is installed in Docker with provider CLIs pinned for linux-x64. The `quota-cron` sidecar accepts only `https://` or `http://factory-backend:` URLs, so nothing ran the Quota Refresher on a timer outside Docker.

## Considered Options

- **UI only against an already deployed backend.** Rejected. A fresh user could not configure anything without a VPS first.
- **Docker Compose for development.** Rejected. It needs Docker, gives the backend no hot reload, and the Python-only prerequisite is smaller.
- **No login on loopback.** Rejected for the reason in decision 2.
- **Data in a repository `.data/` directory.** Rejected. It risks committing plaintext credentials and gives each worktree its own copy.
- **A tunnel for in-sandbox pool status.** Deferred. One status command does not justify a new network dependency.

## Consequences

- Python 3.11 or newer and Node are prerequisites for development, in addition to Modal access for launching.
- `images.yml` stops building the `quota-cron` image once S0 lands, and the Factory Host redeploys without the sidecar.
- Implementation must resolve a few existing behaviors: seeding of Modal tokens with `setdefault`, the cached Modal clients, `DEFAULT_ORG` read at import time, and the `0.0.0.0` default bind.
- Deploy forwarding returns 502 without a Deployment Backend; in a Local Factory it is replaced by the clear message in decision 8.

## Unverified

- That the `codex` and `claude` npm packages install cleanly on macOS arm64, and that `sops` publishes macOS builds that fit the checksum scheme.
- The `uvicorn` `--app-dir` behavior from the repository root.
- Whether any Python 3.12-only syntax exists in the backend, since `pyproject.toml` allows 3.11.
- The exact failure when a required provider binary is missing during a quota run.
