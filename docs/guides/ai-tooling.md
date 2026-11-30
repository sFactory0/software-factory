# AI Developer Tooling

Modal Sandboxes provide pre-configured integrations for autonomous coding agent harnesses and browser automation tools, consolidated under **T3 Code** ([ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

## Integrated Tooling Matrix

| Tool | CLI Flag | Port / Ingress | Description |
| :--- | :--- | :--- | :--- |
| **T3 Code** | `--t3` | Port `3775` (Encrypted Tunnel) | Visual coding agent harness with terminal, file editor, worktree orchestration, and mobile pairing QR. Orchestrates Antigravity (`gemini-4-hydrogen` default builder model), OpenCode, Codex, and Claude Code providers. |
| **Headless Chromium** | `--browser` | Local Headless | Pre-baked Playwright Chromium for headless browser automation and MCP tooling (also implied by `--t3`, which adds `/opt/t3/t3 browser setup`). Full Google Chrome is installed separately by `--xfce`. |

---

## 1. T3 Code Server (`--t3`)

Passing `--t3` provisions the T3 Code server inside the sandbox:
- Starts the T3 Code server (`t3 serve`) on internal port `3775`.
- Defaults new threads to isolated Git worktrees (`"defaultThreadEnvMode": "worktree"` in `/root/.t3/userdata/settings.json` when unset, and in the repository's root `t3.json`).
- Mounts `t3code-usage-v1` at `/root/.t3-storage` and synchronizes supported conversation state, provider transcripts, and usage caches. Arbitrary repository files and worktrees require Git or filesystem snapshots.
- Generates an encrypted pairing URL and prints an ASCII QR code in your terminal on launch.
- Scan the QR code or click the pairing URL to connect your desktop app, browser, or mobile device directly to the sandbox.

```bash
modal-sandbox -r my-repo --t3
```

### Integrated Providers in T3 Code

When `--t3` is enabled, the sandbox automatically provisions provider backends:
- **Antigravity Provider**: Official Antigravity CLI runtime staged under `/root/.t3/tools/antigravity-acp/linux-x64`; startup configures accounts from `ANTIGRAVITY_TOKENS`. The older PAR runtime is historical (see [ADR 0076](../adr/0076-t3-code-v0-1-11-and-official-antigravity-cli-runtime.md)).
- **OpenCode Provider**: Pre-baked `/root/.opencode/bin/opencode` binary with configuration and `OPENCODE_GO_API_KEY` injected into `~/.config/opencode/opencode.env`.
- **Codex Provider**: Pre-installed Codex CLI on newly built T3 images. Use `codexprofile login` to sign in through ChatGPT. Factory supplies native Codex subagent defaults of `gpt-6-luna` with `xhigh` reasoning effort; see [Codex subagent defaults](#codex-subagent-defaults).
- **Claude Provider**: Pre-installed Claude Code CLI (`@anthropic-ai/claude-code`) on newly built T3 images. Use **Factory Dashboard → Claude Profiles** or `claudeprofile login` to sign in. Every sandbox launches with `CLAUDE_CODE_SUBAGENT_MODEL=claude-haiku-5-5`, so Claude Code subagents (Explore, Plan, and custom agents) run on Haiku 5.5 regardless of the main session's model and any per-agent `model` setting.
- **Writing Model**: One model, chosen in **Factory Dashboard → Settings**, is selected in T3 Code as both `sourceControlWriterModelSelection` and `textGenerationModelSelection` (pull request text, commit messages, branch names) and drafts Scratchpad Issues. Choices: Antigravity Gemini 4 Hydrogen Low (default), Codex `gpt-6-luna`, Claude `claude-haiku-5-5`, or OpenCode `opencode/mimo-v2.6-flash-free`, each at low effort. There is no fallback. After T3 is ready the launcher applies the saved model (`shared/writing_model.py`) on fresh launches and snapshot resumes, overwriting T3's selection; it is applied only where usable (a sandbox that holds a signed-in Codex or Claude profile, an authenticated Antigravity account, or an enabled OpenCode provider), otherwise T3's selection is left unchanged and the launch log says why. **Apply to running sandboxes** patches `settings.json` in running sandboxes, relying on T3's settings file watcher. See [ADR 0115](../adr/0115-unified-writing-model-and-default-repository.md).
- **Developer Command Utilities**: System-wide `agyq` (direct Gemini query CLI), `agyprofile` (Antigravity account profile switcher), `codexprofile`, and `claudeprofile` are available in `/usr/local/bin`.

> [!NOTE]
> Standalone launch flags (`--agy`, `--opencode`, `--pi`, `--herdr`) have been retired in favor of native T3 Code orchestration (see [ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

---

### Persistence and connection options

Use `--t3-port` to change the server port and `--t3-ssh-host` to select the SSH alias used in editor links. `--t3-usage-volume <name>` selects the history volume; `--no-t3-persist` disables history synchronization. These require `--t3`, and the last two options are mutually exclusive. Codex Profiles are configured independently of T3 history persistence.

### Codex subagent defaults

Every Factory launch writes the factory-managed `/etc/codex/config.toml` before sandbox services start, including launches from older Filesystem Snapshots. The source is `sandboxes/shared/codex-config.toml`:

```toml
[agents]
default_subagent_model = "gpt-6-luna"
default_subagent_reasoning_effort = "xhigh"
```

These are sandbox-wide defaults for native Codex subagents. They do not change the main conversation model. T3 delegates have their own [delegation settings](#t3-delegation-defaults). Codex user and trusted project configuration, custom agent files, and explicit spawn settings can override them. See [Codex configuration precedence](https://learn.chatgpt.com/docs/config-file/config-basic#configuration-precedence) and [subagent settings](https://learn.chatgpt.com/docs/agent-configuration/subagents).

Factory owns this system configuration file and replaces it on each launch. Codex Profile volumes and their credentials are not modified. Changes to these factory defaults reach Factory Dashboard launches after deploying the updated Factory Backend; reconnecting to an already running sandbox does not rerun provisioning. Start a new Codex session after changing the file in a running sandbox.

### T3 delegation defaults

Factory builds T3 Code 0.1.11 from pinned source with delegation-specific server settings. A `delegate_task` call that omits provider, model and options uses **Codex `gpt-6-luna` with `xhigh` reasoning**. If that selection is unavailable, disabled for the project, missing authentication/model support, or reports exhausted quota, T3 checks **Claude `claude-haiku-5-5`** before creating the child. Claude must be installed, enabled for that project, authenticated, advertise the model and have usable reported quota. If neither selection works, the call fails with the reason. A missing quota report cannot predict a provider rejecting the next request.

This applies to T3 `delegate_task` regardless of the parent's provider. It leaves the parent and general new-thread defaults unchanged. Explicit provider, model or options (including an empty options array) use normal explicit-target validation and do not invoke automatic fallback. Accepted requests retain their child selection when retried with the same `clientRequestId`. A started child is never replayed on another model after a runtime error. Selection and successful fallback reasons appear as `orchestrator-mcp.delegation-route` entries in `/tmp/t3.log`; `orchestrator_capabilities` also reports both configured selections.

The settings live in `/root/.t3/userdata/settings.json`:

```json
{
  "delegationDefaultModelSelection": {
    "instanceId": "codex",
    "model": "gpt-6-luna",
    "options": [{ "id": "reasoningEffort", "value": "xhigh" }]
  },
  "delegationFallbackModelSelection": {
    "instanceId": "claudeAgent",
    "model": "claude-haiku-5-5",
    "options": []
  }
}
```

Factory fills only absent keys immediately before `t3 serve`, after any history-volume hydration. Saved selections and explicit `null` values survive fresh and snapshot launches. Set the default key to `null` to restore parent inheritance, or the fallback key to `null` to disable fallback. Native Codex and Claude subagent settings remain independent.

The source commit, Node/pnpm versions and download checksums are recorded in `sandboxes/shared/t3_runtime/manifest.json`; `runtime.patch` contains the schema, resolver and tests, plus the existing SSH-host and provider-order changes previously applied as binary patches. `build.sh` checks the patch, runs the TypeScript check and focused upstream tests, builds the executable, and retains matching official client/native assets. The build needs network access and initially takes several minutes. Modal caches the image layer. Snapshot launches verify the build marker and executable checksum, rebuilding a missing, changed or older runtime before services start. The Python package includes these build inputs for installed CLI and Backend launches.

Updating Factory Backend makes these defaults available to subsequent Dashboard launches; the current running server is not replaced. Upstream T3 builds do not consume these added settings. Keep the Factory-patched runtime when upgrading T3; its general `fallbackModelSelection` setting does not control delegate calls.

### Codex Profiles

Set `CODEX_PROFILE_VOLUME_PREFIX` in the factory environment to enable saved Codex Profiles in the selected Modal workspace and environment. Only A/C are eligible for sandbox attachment; B is reserved for the Quota Refresher. The launcher creates volumes with suffixes `-a`, `-b`, and `-c`, using a separate prefix for `--testing`. Profile allocation is serialized by the Factory Backend for both dashboard and current CLI launches. A running sandbox keeps its assigned Codex Profile until Modal reports that the sandbox has exited.

Open **Factory Dashboard → Codex Profiles**, select the destination **Modal Profile** in the header, and verify the displayed environment and volume prefix. Toggle **Testing volumes** only for the separate test pool. Choose **Login** or **Re-login** on A, B, or C, open the OpenAI link, and enter the displayed one-time code. Device-code login must be enabled in your ChatGPT security settings or workspace permissions. The page reports **Sign-in saved** only after the credentials reach the selected persistent volume.

Login is blocked while the profile has an active or unknown sandbox owner, is being used by the Quota Refresher, or already has a login reservation. Pending attempts resume on page refresh or return, have a **Cancel login** action, and expire within 15 minutes including startup. Failed, cancelled, or expired authentication leaves any previously saved credentials intact. The displayed account and last-login metadata come from successful dashboard sign-ins; older profiles can show **Unknown**. Credential presence does not establish current provider validity.

Local CLI launches with a configured profile pool must supply `MODAL_SANDBOX_ENDPOINT_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD`, with the same `CODEX_PROFILE_VOLUME_PREFIX` as the backend. The current launcher reserves A/C through the authenticated backend before mounting a volume and verifies the returned volume identity. A failed or ambiguous reservation is not bypassed. If both A/C are busy, existing sandbox launch behavior allows local sign-in without an attached shared profile.

Deploy the updated backend and update all CLI launchers before using dashboard login; older independent allocators must not coexist with the new login reservations. The Basic-authenticated administrative routes are `/api/codex-admin` (pool status), `/{label}/login` (start/resume), `/{label}/login/{attempt_id}/cancel` (cancel), `/{label}/refresh` (release a stale **Sandbox Claim**), and `/sandbox/reserve`, `/sandbox/bind`, and `/sandbox/release` (CLI allocation, recording the created sandbox, and giving a failed launch's claim back). The existing signed Bearer `/api/codex/profiles` endpoint remains read-only and does not authorize these routes.

If a credential upload response is lost, the profile stays reserved until the authority confirms the exact saved credential digest. An unconfirmed save appears as **unknown** and cannot be bypassed by starting another login. Refresh the page to reconcile a completed save; an unresolved storage failure needs operator investigation before the profile can be reused.

- `codexprofile current` prints the Codex Profile attached to this sandbox.
- `codexprofile login` starts device sign-in for this sandbox and saves the session on its assigned volume. With no attached Codex Profile, the login is local to the sandbox.
- `codexprofile status` shows the local login and which sandbox owns each Codex Profile if pool-wide status is configured. A saved login indicates a credential file is present. If the session stops working, sign in again from the sandbox holding that session, or release that sandbox and use dashboard Re-login. An unknown owner keeps the Codex Profile unavailable until the launcher can verify its last sandbox.

For pool-wide status, set the HTTPS `MODAL_SANDBOX_ENDPOINT_URL` and a random `CODEX_STATUS_SECRET` on both the launch host and the Factory Backend. Configure both for the same Modal workspace and environment. The launch host gives the sandbox a credential that only grants access to the Codex Profile status endpoint.

### Claude Profiles

Set `CLAUDE_PROFILE_VOLUME_PREFIX` in the factory environment to enable saved Claude Profiles in the selected Modal workspace and environment. Only A/C are eligible for sandbox attachment; B is reserved for the Quota Refresher. The launcher creates volumes with suffixes `-a`, `-b`, and `-c`, using a separate prefix for `--testing`. Each sandbox mounts the `/claude-home` subdirectory at `/root/.claude-profile` (`CLAUDE_CONFIG_DIR`) so single-use rotating OAuth refresh tokens are never shared concurrently across running sandboxes.

Open **Factory Dashboard → Claude Profiles**, select the destination **Modal Profile**, verify the environment and volume prefix, and toggle **Testing volumes** for the test pool. Choose **Login** or **Re-login** on A, B, or C, open the Anthropic OAuth link, authorize, and paste the returned `code#state` back into the profile card. The Factory Backend verifies the state, exchanges the PKCE code for `.credentials.json` + `.claude.json` (`0600`), verifies authentication with `claude auth status`, and writes both files atomically to the profile volume. OAuth access and refresh tokens stay out of dashboard responses and SQLite state; the backend stores temporary PKCE state and the verifier in SQLite so pending attempts survive restarts.

Local CLI launches with `CLAUDE_PROFILE_VOLUME_PREFIX` configured must also supply `MODAL_SANDBOX_ENDPOINT_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` so `modal-sandbox` reserves A/C through `POST /api/claude-admin/sandbox/reserve`, then records the created sandbox through `/sandbox/bind` or gives the claim back through `/sandbox/release`. Deploy the Factory Backend first, then its ingress (`modal-sandbox infra dashboard` re-renders Caddy), then upgrade CLIs: an older backend or ingress answers 404 to `bind` and `release`, which the launcher logs and tolerates. If A/C are both occupied, T3 sandboxes still start with Claude Code enabled using sandbox-local `none (manual sign-in)` state. Inside a sandbox, run `claudeprofile current`, `claudeprofile login`, or `claudeprofile status` (backed by `CLAUDE_STATUS_SECRET` and signed Bearer tokens against `/api/claude/profiles`). See [ADR 0113](../adr/0113-dashboard-claude-profile-login.md).

### Antigravity Profiles

Open **Antigravity Profiles** in the Factory Dashboard to add a named Google account. Choose **Sign in with Google**, open the authorization link, and paste either the authorization code or the final `https://antigravity.google/oauth-callback` URL into the account card. Factory uses the pinned native CLI's PKCE flow in an isolated temporary directory, verifies the saved credentials and Google identity, and persists them on the Factory Host. Login does not send a model request or depend on the quota endpoint.

The same collection serves every Modal Profile and testing/production environment. Fresh Dashboard, Builder, and CLI `--remote` T3 launches receive all signed-in accounts as separate provider choices. The Quota Refresher and Issue Draft Writing Model use the same host collection, without an exclusive B account or sandbox claims. Ordinary local CLI launches keep their local environment configuration. Existing sandboxes and snapshot behavior are not migrated.

Configure `ANTIGRAVITY_CLIENT_ID` and `ANTIGRAVITY_CLIENT_SECRET` to match the pinned CLI's OAuth client before logging in. Factory checks the client binding and refuses mismatched credentials. At host startup, existing `ANTIGRAVITY_TOKENS` entries import once, preserving their names and provider IDs. Invalid or colliding entries must be corrected before import can complete. After import, the database is authoritative even when every account has been removed; changing the old environment variable does not modify saved host accounts. Back up `factory.db` with the same care as other host-held credentials.

**Rename** changes the display name while preserving provider identity and quota cooldown history. **Sign in again** must use the same Google account; use **Add account** for a different identity. Factory rejects duplicate Google accounts. Imported identities are verified from their current credentials before replacement; an imported entry whose credentials expired before identity verification must be explicitly removed and added anew. **Remove** forgets the account from Factory without revoking Google authorization elsewhere or modifying existing sandbox credential copies.

Pending attempts survive page navigation, offer **Cancel login**, and expire after 15 minutes. A backend restart interrupts pending attempts and requires a new login, while existing saved credentials remain intact. Failed, cancelled, expired, duplicate, or mismatched re-login leaves the previous saved sign-in in place. Revoked refresh credentials show **Sign-in required** rather than deleting the account. Temporary provider errors and quota failures are reported separately. Ordinary sandbox creation can continue with a visible warning; Builder or host operations requiring an unavailable Antigravity sign-in fail with an actionable message rather than switching providers or models.

### Sandbox Claims

A **Sandbox Claim** ties Codex or Claude Profile A or C to the Development Sandbox using it. Only a verifiably running sandbox makes the profile **in use**. If the recorded sandbox cannot be found, the profile shows **reserving** while a launch reserved it within the last five minutes and **stale** afterwards; if Modal cannot verify the sandbox at all, it shows **unknown**. Every state other than **available** blocks login and new launches.

A launch that fails before its sandbox exists releases its own claim immediately, so only a crashed launch or a deleted sandbox leaves a claim behind. For those, **Codex Profiles** and **Claude Profiles** offer **Refresh claim** on A and C. It looks up the recorded sandbox and clears the claim only when that sandbox is absent or has terminated. The claim is kept, with the reason shown, when:

- the sandbox is still running;
- a launch reserved the profile within the last five minutes and its sandbox does not exist yet (the card shows when it can be cleared);
- Modal cannot confirm the sandbox's state, in which case try again.

B is the Quota Refresher, never holds a Sandbox Claim, and has no refresh control. Refresh is refused while a login or Quota Refresher run holds the profile.

## 2. Headless Chromium & Browser Tooling (`--browser`)

Passing `--browser` pre-bakes Playwright Chromium (`uvx playwright install --with-deps chromium`) and system browser libraries into the sandbox image layer:
- Automatically enabled when `--t3` is passed (which also runs `/opt/t3/t3 browser setup`).
- Compatible with Playwright and headless browser automation tools inside containers without a display server.
- Separate from `--xfce`, which installs full Google Chrome (`google-chrome-stable`) on desktop VMs (see [ADR 0070](../adr/0070-xfce-desktop-and-chrome-in-vm-sandboxes.md) and [runtimes](../architecture/runtimes.md)).

```bash
modal-sandbox -r my-repo --browser
```


## Quota Refresher

The Factory Dashboard's **Quotas** tab displays the latest separate five-hour and weekly observations for every configured Antigravity Profile, Codex Profile B, and Claude Profile B (when `CLAUDE_PROFILE_VOLUME_PREFIX` is configured). Antigravity pings use `gemini-4-hydrogen-low`; Codex uses an ephemeral request with its default model; Claude uses `claude -p ... --model haiku --no-session-persistence --tools ""` in an isolated temp `CLAUDE_CONFIG_DIR` with fenced credential write-back. The factory starts eligible unused windows; it cannot force an active provider window to reset or increase the account's quota.

Only Codex and Claude Profiles **A and C** can attach to sandboxes. Profile **B** is reserved exclusively for the Quota Refresher. B must have its own saved independent sign-in before quota checks can succeed. Existing sandboxes attached to B must release it before the refresher can use it; rollout does not stop those sandboxes automatically. Multiple profiles under the same subscription share its account quota; do not copy rotating credentials between profiles.

The `quota-cron` sidecar dispatches `POST /api/quotas/refresh` to `factory-backend:8000` every 30 minutes, where the in-process Quota Refresher evaluates eligibility. The **Automatic Refresher** toggle beside the **Quota Refresher** title enables or pauses scheduled runs. Its subtitle shows **Every 30 minutes** when on and **Turned off** when off; the paused notice also makes this explicit. Automatic runs skip 00:00–06:00 IST and paused refreshers. Quiet hours end at 06:00 IST; a `skipped_paused` result means the saved setting was off, regardless of available quota. A ping requires weekly remaining quota at least 3%, five-hour remaining quota exactly 100%, and an absent/expired reset timestamp or more than 4h58m until reset. Other active windows are skipped. This is an unstarted-window heuristic, not a provider guarantee. Each profile has a durable five-hour cooldown after a ping attempt, including an uncertain/failed request, preventing duplicate spending.

**Check Quotas** fetches numbers without sending a prompt. **Run Refresher Now** bypasses automatic pause and quiet hours, while retaining quota guards and cooldowns. Missing, malformed or failed quota reads produce a visible per-profile error and prevent pings; weekly values are never substituted for five-hour values. Recent runs appear as a responsive card grid, retain every run (including skips) from the past 72 hours, and fetch 20 runs per page. Expired history is hidden by read-only requests and deleted during scheduled run updates. A separate **Automatic refresher changes** section records the last 10 actual enable/pause changes with timestamps, independently of run retention; repeated writes of the same setting do not create entries, and changes predating this logging are unavailable. See [ADR 0104](../adr/0104-quota-refresher-and-vps-cron.md).

After a successful Quota Ping, a missing provider reset time shows **Ping sent; reset pending**. The worker publishes that observation and rechecks quota after waits of 15, 30, 60, and 120 seconds, stopping as soon as a reset is reported or the run approaches its time budget. These follow-up reads send no further pings. If a reset is still absent, the result remains pending until a later quota check confirms it; reset times are never inferred from the ping timestamp. The durable five-hour duplicate-ping cooldown is preserved.
