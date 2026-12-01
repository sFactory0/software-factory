# Factory Dashboard

Next.js 16 + React 19 web dashboard and same-origin Basic-Auth BFF proxy for the Factory Backend ([sandboxes/sandbox/web.py](../sandboxes/sandbox/web.py) and [sandboxes/sandbox/server.py](../sandboxes/sandbox/server.py)).

## Pages & BFF Routes

- **`/` (Builder)**: Prompt-first Builder Workspace launcher with a sandbox picker (running sandboxes whose recorded Sandbox Features cover the selected features, plus **Launch new sandbox**; `GET /api/sandboxes`, `POST /api/apps` with `sandbox_id`), Repository Catalog picker (`GET /api/github/repos`, `POST /api/github/repos/refresh`), model/provider selection, opt-in `web_app` mode, and Factory Apps refresh (`GET /api/apps`) / deletion (`DELETE /api/apps/{app_id}`).
- **`/sandboxes` (Sandboxes)**: Active sandbox discovery with subsection refresh (`GET /api/sandboxes`, which also returns each sandbox's Sandbox Features and workspace count), live lifespan progress bars based on each sandbox's recorded timeout (22 hours for new Factory launches), per-sandbox accrued Modal costs (`GET /api/sandboxes/costs`, `GET /api/sandboxes/costs?refresh=true`), host-global T3 Connect device sign-in/disconnect state (`GET /api/t3-connect`, `POST/DELETE /api/t3-connect/login`, `POST /api/t3-connect/disconnect`), per-sandbox Connect link controls (`POST /api/sandboxes/{id}/t3-connect`), **T3Code Pairing Links** modal (`GET/POST /api/sandboxes/{id}/t3-links`), SSE streaming launch modal (`POST /api/sandboxes/stream`, including the signed-in-only `t3_connect` launch request), terminate, and snapshot capture. Connect is shared across all Modal Profiles, including testing. Connect state polls while OAuth or link lifecycle work is pending and periodically while this page is open.
- **`/snapshots` (Snapshots)**: Persistent snapshot registry listing with subsection refresh (`GET /api/snapshots`), snapshot launch modal, and record deletion. The editable launch name defaults to the recorded Source Sandbox name, without adding `resumed-`; older records derive a suggestion from their snapshot label. T3 Code launches automatically allocate available Codex and Claude Profiles as fresh launches do, with manual sign-in when no profile is available.
- **`/scratchpad` (Scratchpad)**: **Issues** (the default view) for shared, durable Issue Drafts and explicit GitHub publication (`/api/scratchpad/issues`), and **Raw** (`config/raw/`) verbatim notes indexed by the Scratchpad Catalog with subsection refresh (`POST /api/scratchpad/notes/refresh`). Ideas were retired; existing Idea Note files stay in the Central Config Store, hidden.
- **Factory Settings (`/settings`)**: The **Writing Model** (one model, no fallback) and the **Default Repository**, shared by all operators and stored in the Factory Backend's SQLite database. The Writing Model is selected in T3 Code (`sourceControlWriterModelSelection` and `textGenerationModelSelection`) for newly launched sandboxes and drafts Scratchpad Issues. **Apply to running sandboxes** patches running sandboxes best-effort. The Default Repository preselects the Launch Sandbox form, the Builder, and new Issue Drafts. See [ADR 0115](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0115-unified-writing-model-and-default-repository.md).
- **`/codex-profiles` (Codex Profiles)**: Shared operator Login/Re-login for A/B/C using OpenAI device-code sign-in; follows and syncs with the header Modal Profile (defaulting to the active default Modal Profile when the header filter is `"all"`), adds an inline Modal Profile selector, exposes a manual Refresh (`GET /api/codex-admin`) button, and keeps an isolated testing-volume switch. Shows destination environment, role, saved account metadata, credential presence, owner, and last attempt. Pending attempts survive page navigation, support Cancel, and expire within 15 minutes. Backend reservations exclude sandbox and quota work; failed/cancelled authentication preserves the previous credentials. Administrative APIs use Basic auth under `/api/codex-admin`, separate from the sandbox Bearer status endpoint `/api/codex/profiles`.
- **`/claude-profiles` (Claude Profiles)**: Shared operator Login/Re-login for Claude A/B/C using Anthropic OAuth PKCE (`code#state` paste) against `/api/claude-admin`; mirrors Modal Profile selection, testing-volume toggle, reservation exclusion, and failure/cancellation preservation, separate from the sandbox Bearer status endpoint `/api/claude/profiles`.
- **`/antigravity-profiles` (Antigravity Profiles)**: Host-wide named Google accounts with Add, Rename, Sign in again, and Remove, managed through Basic-authenticated `/api/antigravity-admin`. The pinned CLI runs an isolated PKCE login; operators open its authorization link and paste a code or final callback URL. Attempts survive page navigation, expire after 15 minutes, and can be cancelled. The host persists verified credentials in private SQLite storage; fresh hosted T3 launches, quota operations, and Issue Draft writing use this same account collection. No A/B/C slots, Modal Profile selector, testing-volume switch, or sandbox reservations apply. Rename retains provider identity; Remove forgets locally without globally revoking Google authorization. Old environment tokens import once, and interrupted/failed re-login preserves the saved sign-in.
- **`/quotas` (Quotas)**: Separate five-hour/weekly provider observations, reset countdowns, errors, responsive run cards for the past 72 hours with server-side pagination (20 runs per page), read-only Refresh (`GET /api/quotas`), an **Automatic Refresher** toggle beside the Quota Refresher title, a separate timestamped log of the last 10 enable/pause changes, read-only **Check Quotas**, and **Run Refresher Now**. Codex B and Claude B are refresher-only; A/C serve sandboxes. Antigravity uses Gemini 4 Hydrogen Low; Claude uses Haiku in isolated temporary credentials.
- **Header Service Links**: When `APPS_BASE_DOMAIN` is configured, the authenticated shell header links directly to **Resources Dashboard** (`https://resources.<APPS_BASE_DOMAIN>`), **Deployment Dashboard** (`https://deploy.<APPS_BASE_DOMAIN>`), and **Factory Docs** (`https://docs.<APPS_BASE_DOMAIN>`).
- **API Proxy & Health**: `/api/health` provides an unauthenticated container health check (including `apps_base_domain` and `dashboard_commit` metadata for the UI); `/api/[...path]` forwards `GET`, `POST`, and `DELETE` requests to `SANDBOX_CONTROL_PLANE_URL` with Basic Auth and unbuffered SSE pass-through. Next.js middleware enforces Basic Auth against `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` (returning `500` in production if unset).
- **Standalone Deployment Console**: Production deploys from GitHub `main` to `https://<APPS_BASE_DOMAIN>` can be triggered from the standalone **Deployment Dashboard** app ([dashboard-deployer/README.md](../dashboard-deployer/README.md), hosted at `https://deploy.<APPS_BASE_DOMAIN>`).

## Launch profile preview

With T3 Code enabled, the **Launch Fresh Sandbox** form shows the Claude and Codex Profiles selected for the current Modal Profile and testing mode before **Launch Sandbox**. The authenticated `GET /api/sandboxes/launch-profiles` endpoint uses the Profile Pool's launch selection rules: A/C only, preferring a saved sign-in; B remains reserved for the Quota Refresher. Saved account metadata is shown when available. An unsigned profile, an exhausted pool, or an unconfigured pool is clearly marked as requiring manual sign-in.

Opening the form and **Refresh profiles** place no Sandbox Claims or Login Attempt holds. Changing Modal Profile or testing mode refreshes the preview; T3 Code disabled skips the lookup. Loading or failed previews block T3 launch until a valid preview is available. The form sends the reviewed selection with the launch request; the pool checks its scope, selected volume, and saved sign-in revision under the claim lock. A changed selection stops launch before creating a sandbox and releases any earlier provider claim. The form refreshes after a failed launch so the operator can review the current profiles before retrying. Existing CLI, Builder, and snapshot callers without a preview retain automatic allocation.

Deploy the Factory Backend and dashboard together, or deploy the backend first during a rolling upgrade. The new dashboard requires the preview endpoint for T3 launches; older dashboard clients can continue omitting the optional preview.

## Monthly free credits

The Sandboxes page loads **Starter credit estimate** cards from `GET /api/billing/summary?profile=<name|all>` on entry and Modal Profile changes. **Refresh credits** performs another read; dashboard polling does not refresh these cards. **All Profiles** groups aliases into one card per distinct Modal Workspace and keeps workspace balances separate.

Figures assume a $30 Starter monthly allowance with no promotional credits: estimated used is the API's credit deduction, and estimated remaining is $30 minus that deduction. Storage and network allowances are excluded. Missing, non-finite, positive, or over-$30 credit adjustments show unavailable. UTC month dates, usage recorded so far, last-updated time, and a Modal billing verification link accompany each card. Failed reads preserve last-good values only for the same workspace and month, clearly marked stale; fallback caches are in memory and do not survive backend/browser restarts.

## Scratchpad Issues

The repository starts on the Default Repository from Factory Settings; choose another from the Repository Catalog (use **Refresh repositories** if needed), then select **New issue draft**, and describe a bug or feature. **Improve** prepares an editable title and Markdown body using the destination's bug/feature template, including Markdown templates and GitHub Issue Forms; generic templates cover repositories without a matching template. It omits unknown template values and removes sections left empty, keeping known values, prose, and literal code. Cleanup applies to AI improvements before review; saved operator edits and publication are not rewritten. Review the rendered preview, answer follow-up questions, and Improve again as needed. You may explicitly acknowledge missing facts as unknown; those questions are included in the published body. Changing the destination, issue type, or original request requires another improvement before creation.

Issues uses the single **Writing Model** chosen in Factory Settings (Antigravity Gemini 4 Hydrogen Low by default, or Codex `gpt-6-luna`, Claude `claude-haiku-5-5`, or OpenCode `opencode/mimo-v2.6-flash-free`), with no fallback to another model. Codex and Claude run on the Quota Refresher's profile B in the Factory Backend and never attach to a sandbox; OpenCode free models need no credentials. The model receives supplied text and templates rather than repository code, with tool use disabled and factory credentials excluded from its environment. The combined prompt, draft, answers, and templates must fit the existing 32,000-character AI input limit. Model failures preserve the draft and allow a retry with the same model.

Drafts auto-save to Factory Backend's SQLite database (`factory.db`) through atomic `FactoryStateStore` transactions and survive reloads and deployments. They are shared among authenticated operators and grouped by repository, independently of the Raw file catalog. A per-tab browser recovery buffer preserves unsaved edits across reloads. Stale saves produce a conflict; copy local text before choosing **Load saved version**. Late AI results cannot replace newer editor text. **Discard draft** removes an unpublished draft from the active list.

**Create GitHub issue** publishes only the reviewed draft. The backend validates organization ownership, catalog membership, and repository availability; GitHub enforces token permissions. The existing backend `GH_TOKEN` needs Issues write access and repository contents read access for templates. Only existing `bug` or `enhancement` and `needs-triage` labels are requested. Successful creation removes the active draft and shows the issue link. **Browse issues on GitHub** opens the selected repository's Issues page; published issue editing happens on GitHub.

The backend records publication intent before sending a creation request and includes a hidden draft identifier in the body. If the response cannot be verified, **Needs verification** blocks edits, discard, and another creation attempt. **Check GitHub again** scans actual issue bodies, including closed issues, and recovers a unique matching issue. Reconciliation is bounded to the 2,000 most recently created issue/PR entries; a removed marker, ambiguous matches, or an older issue can require operator investigation. A missing match never authorizes a duplicate POST. See [ADR 0110](../docs/adr/0110-scratchpad-issue-drafts-and-github-publication.md).

### Working on open issues

Switch **Issues** from **Drafts** to **Open on GitHub** to list the chosen repository's open issues (never pull requests), most recently updated first, five at a time; **Load more** fetches the next five and **Refresh** starts over. There is no search or label filter, and "All repositories" asks for one repository. The Factory Backend reads the list live from GitHub with its `GH_TOKEN` (Issues read access) and stores nothing.

Tick issues to select them; the selection survives **Load more** and **Refresh** and is cleared by **Clear** or a repository change. **Open in Builder** fills the Builder: the repository on its default branch, a prompt rendered from the **Work on Issues Template**, the workspace name `Issues #12 #15 …` (which also names the workspace branch), and **web app** off so the prompt you review is all the agent receives. Model, sandbox choice, and Sandbox Features stay as last used, and replacing a different Builder prompt asks first. Review everything in the Builder and launch there; one Builder Workspace covers all selected issues. Nothing is labelled, assigned, or commented on GitHub.

The template lives in **Factory Settings → Work on Issues**, shared by every operator and every repository. `{{issues}}` becomes one `- #N Title — URL` line per issue (appended at the end when the placeholder is missing); issue bodies are left for the agent to read with `gh`. The default asks the agent to handle the issues in order, one commit each, skip unclear ones with a reason, and open one pull request with a `Closes #N` line per finished issue. **Reset to default** restores it, and an empty template cannot be saved. See [ADR 0123](../docs/adr/0123-scratchpad-issue-selection-and-work-on-issues-template.md).

## Local Development

Install dependencies from the monorepo root:

```bash
pnpm install
```

Ensure `SANDBOX_CONTROL_PLANE_URL` (e.g. `http://127.0.0.1:8000` with local `uvicorn sandbox.server:app`), `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` are configured in `dashboard/apps/web/.env` (see [dashboard/.env.example](.env.example)) or the environment:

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
# Pull GHCR images and deploy /opt/sandbox-dashboard (https://<APPS_BASE_DOMAIN>)
modal-sandbox infra dashboard

# Or build local changes directly on the VPS
modal-sandbox infra dashboard --local-build

# Deploy standalone Deployment Dashboard to /opt/dashboard-deployer (https://deploy.<APPS_BASE_DOMAIN>)
modal-sandbox infra deployer
```

Apex deployment runs `factory-backend` (`:8000`, with `/opt/sandbox-dashboard/.data/factory.db`), `sandbox-dashboard-web` (`:3000`, talking over Docker network via `SANDBOX_CONTROL_PLANE_URL=http://factory-backend:8000`), and `quota-cron` in `/opt/sandbox-dashboard`. Caddy `/opt/caddy/conf/sites/apps-wildcard.caddy` routes `https://<APPS_BASE_DOMAIN>` to `sandbox-dashboard-web:3000` while forwarding `/launch`, `/snapshot`, `/health`, `/api/version`, `/api/codex/profiles`, `/api/claude/profiles`, `/api/codex-admin/sandbox/{reserve,bind,release}`, `/api/claude-admin/sandbox/{reserve,bind,release}`, and `/api/internal/maintenance/*` directly to `factory-backend:8000`, and cleans up any retired `/opt/sandbox-dashboard-staging` stack or route. Each deploy records `NEXT_PUBLIC_DASHBOARD_COMMIT` so the UI displays its deployed commit beside the Factory Backend commit badge.


Production deployment also starts `quota-cron`, a sidecar calling `http://factory-backend:8000/api/quotas/refresh` every 30 minutes at UTC minute 00/30, where `factory-backend` executes the in-process Quota Refresher with provider credentials stored on the Factory Host. Automatic runs skip 00:00–06:00 IST and paused refreshers; manual runs bypass those two controls. Both enforce the weekly 3% guard, unused-window rule, and duplicate suppression. Fetch failures appear on the Quotas page and prevent dummy messages. Successful pings without a reported reset show **Ping sent; reset pending** while bounded quota-only rechecks run. The reset is never inferred and duplicate-ping cooldowns are retained. Enable/pause changes are logged only when the saved setting actually changes; earlier changes cannot be reconstructed. B must be signed in and released from any older sandbox before use. Use **Codex Profiles → B → Login** to establish its independent sign-in. Deploy the backend and update CLI launchers together before using profile login so all allocators honor the same reservations.
