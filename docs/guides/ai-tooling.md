# AI Developer Tooling

Modal Sandboxes provide pre-configured integrations for autonomous coding agent harnesses and browser automation tools, consolidated under **T3 Code** ([ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

## Integrated Tooling Matrix

| Tool | CLI Flag | Port / Ingress | Description |
| :--- | :--- | :--- | :--- |
| **T3 Code** | Always included | Port `3775` (Encrypted Tunnel) | Visual coding agent harness with terminal, file editor, worktree orchestration, and mobile pairing QR. Orchestrates the configured Antigravity, OpenCode, Codex, and Claude Code providers. |
| **Headless Chromium** | Always included | Local Headless | Pre-baked Playwright Chromium for headless browser automation and MCP tooling. T3 also runs `/opt/t3/t3 browser setup`. Full Google Chrome is installed separately by `--xfce`. |

---

## 1. T3 Code Server

Every new Development Sandbox includes the T3 Code server:
- Starts the T3 Code server (`t3 serve`) on internal port `3775`.
- Defaults new threads to isolated Git worktrees (`"defaultThreadEnvMode": "worktree"` in `/root/.t3/userdata/settings.json` when unset, and in the repository's root `t3.json`).
- Stars the Orchestration Spec's `t3.favorites` entries in the T3 Code model menu when a new sandbox has no saved Favorites. A restored sandbox keeps the Favorites already saved in its `settings.json`.
- Mounts `t3code-usage-v2` at `/root/.t3-storage` and synchronizes usage records only: per-sandbox usage-cache deltas, slim Antigravity usage data, and per-sandbox OpenCode databases. Claude/Codex transcripts and Antigravity message content are not copied. `--testing` launches skip the mount. Arbitrary repository files and worktrees require Git or filesystem snapshots.
- Generates an encrypted pairing URL and prints an ASCII QR code in your terminal on launch.
- Scan the QR code or click the pairing URL to connect your desktop app, browser, or mobile device directly to the sandbox.

```bash
modal-sandbox -r my-repo
```

### Integrated Providers in T3 Code

The sandbox automatically provisions provider backends:
- **Antigravity Provider**: Official Antigravity CLI runtime staged under `/root/.t3/tools/antigravity-acp/linux-x64`; startup configures Sign-ins from `ANTIGRAVITY_TOKENS`. The older PAR runtime is historical (see [ADR 0076](../adr/0076-t3-code-v0-1-11-and-official-antigravity-cli-runtime.md)).
- **OpenCode Provider**: Pre-baked `/root/.opencode/bin/opencode` binary with configuration and the OpenCode Go API key injected into `~/.config/opencode/opencode.env`. Fresh hosted launches take the key from the [OpenCode Sign-in](#opencode-sign-in) on the Factory Host; local CLI launches use `OPENCODE_GO_API_KEY`.
- **Codex Provider**: Pre-installed Codex CLI on newly built T3 images. Use `codexprofile login` to sign in through ChatGPT. Factory compiles Codex's native subagent defaults from the [Orchestration Spec](#orchestration-spec); see [Codex subagent configuration](#codex-subagent-configuration) and [Delegated tasks](#delegated-tasks-in-t3-code).
- **Claude Provider**: Pre-installed Claude Code CLI (`@anthropic-ai/claude-code`) on newly built T3 images. Use **Factory Dashboard → Providers → Claude** or `claudeprofile login` to sign in. Claude's subagent model policy is compiled from the [Orchestration Spec](#orchestration-spec) into `/etc/claude-code/managed-settings.json`; delegated T3 tasks are covered separately in [Delegated tasks](#delegated-tasks-in-t3-code).
- **Writing Model**: One model, chosen in **Factory Dashboard → Settings** from the Orchestration Spec's Writing Model catalog, is selected in T3 Code as both `sourceControlWriterModelSelection` and `textGenerationModelSelection` (pull request text, commit messages, branch names) and drafts Scratchpad Issues. The spec supplies the catalog, selected entry and provider options; there is no fallback. After T3 is ready the launcher applies the saved model (`shared/writing_model.py`) on fresh launches and snapshot resumes, overwriting T3's selection; it is applied only where usable (a sandbox that holds a signed-in Codex or Claude Sign-in, an authenticated Antigravity account, or an enabled OpenCode provider), otherwise T3's selection is left unchanged and the launch log says why. **Apply to running sandboxes** patches `settings.json` in running sandboxes, relying on T3's settings file watcher. See [ADR 0115](../adr/0115-unified-writing-model-and-default-repository.md).
- **Developer Command Utilities**: System-wide `codexprofile` and `claudeprofile` are available in `/usr/local/bin`.

> [!NOTE]
> Standalone launch flags (`--agy`, `--opencode`, `--pi`, `--herdr`) have been retired in favor of native T3 Code orchestration (see [ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

---

### Skill discovery in the composer

The `$` picker lists skills from the selected Provider for the thread's current workspace; it does not scan `.agents/skills` itself. In the pinned T3 Code 0.1.11, T3 Code keeps the Provider's skill list for each workspace for five minutes and refreshes it when you type after the snapshot expires.

OpenCode discovers a new worktree's skills lazily. The first request can arrive while OpenCode is still scanning, so the picker can show only OpenCode's built-in skills (`OpenCode`, `Report`, and `Browser`) and omit repository skills such as `.agents/skills/plan`. After the snapshot expires, open `$` and type again; the picker refreshes it. **Restart agent session** reloads the agent's skill list, but not the composer's per-workspace snapshot, so it does not by itself repopulate the `$` picker.

Upstream T3 Code 0.1.12 reworked the OpenCode scan so the workspace read waits for the scan to finish. The factory receives that behavior when `T3_VERSION` moves past 0.1.11, following [Changing the pinned T3 version](#changing-the-pinned-t3-version).

### Persistence and connection settings

T3 uses port `3775`, the sandbox instance name as its SSH alias, and the `t3code-usage-v2` volume for usage records only. These are fixed launch settings. `--testing` launches do not mount the volume; Codex Sign-ins are configured independently. See [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md).

### Changing the pinned T3 version

The T3 version, release URL, and SHA-256 are pinned together in `sandboxes/shared/image/_versions.py` (`T3_VERSION`, `T3_TAR_URL`, and `T3_SHA256`; see [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md)). Before changing them, make sure no sandbox is running and run `t3-usage-sync compact` under the old T3 version. This merges same-version usage-cache deltas into the base cache and deletes the compacted deltas. Then update the pin; T3's own cache migration can carry the history across versions.

### Codex subagent configuration

Every Factory launch compiles the effective Orchestration Spec into factory-managed `/etc/codex/config.toml` before sandbox services start, including launches from older Filesystem Snapshots. The spec's `subagents` section is the source of native Codex subagent defaults and delegation policy. The compiler maps the `default` role's `native.codex` and `delegate.effort` fields to Codex's `default_subagent_model` and `default_subagent_reasoning_effort` keys. This schematic example uses placeholders resolved by the compiler:

```toml
[agents]
default_subagent_model = "<subagents.roles.default.native.codex>"
default_subagent_reasoning_effort = "<subagents.roles.default.delegate.effort>"
```

The compiled `[agents]` values set sandbox-wide defaults for native Codex subagents and do not change the main conversation model. Codex user and trusted project configuration, custom agent files, and explicit spawn settings can override them. See [Codex configuration precedence](https://learn.chatgpt.com/docs/config-file/config-basic#configuration-precedence) and [subagent settings](https://learn.chatgpt.com/docs/agent-configuration/subagents). The file's `developer_instructions` cover T3 delegated tasks, described in [Delegated tasks](#delegated-tasks-in-t3-code).

Factory owns this system configuration file and replaces it on each launch. Codex Sign-in volumes and their credentials are not modified. Changes to the spec reach new Factory Dashboard launches after saving; reconnecting to an already running sandbox does not rerun provisioning. Use **Apply to running sandboxes** to write the compiled files to running sandboxes, then start a new Codex session for session-scoped changes.

### Orchestration Spec

The operator-editable Orchestration Spec is managed in **Factory Dashboard → Settings → Orchestration**. The Python section registry is the source for its section shape and for this generated field catalog. The Factory Backend validates the saved YAML and compiles it into sandbox configuration files; sandboxes do not parse the YAML.

Saving changes the defaults used by future launches. **Apply to running sandboxes** reports a result for each sandbox, including which files were applied and whether a new session, relaunch, or new sandbox is needed. T3 defaults are read when a sandbox starts, so an applied `/run/factory/t3-defaults.json` is reported under `needs_new_sandbox`.

<!-- generated:orchestration-sections - edit the registry, then run python -m sandbox.docgen -->
| Section | Field | Description |
| --- | --- | --- |
| **Subagents** (`subagents`) | `roles` | Named Subagent Roles. |
| **Subagents** (`subagents`) | `roles.*.delegate` | Cross-provider delegation target. |
| **Subagents** (`subagents`) | `roles.*.delegate.provider` | Registered Provider used for delegation. |
| **Subagents** (`subagents`) | `roles.*.delegate.model` | Provider model identifier. |
| **Subagents** (`subagents`) | `roles.*.delegate.effort` | Provider-specific effort setting. |
| **Subagents** (`subagents`) | `roles.*.native` | In-harness model for native subagents. |
| **Subagents** (`subagents`) | `roles.*.native.claude` | Configured claude value. |
| **Subagents** (`subagents`) | `roles.*.native.codex` | Configured codex value. |
| **Subagents** (`subagents`) | `roles.*.fallback` | Ordered alternate delegation targets. |
| **Subagents** (`subagents`) | `roles.*.fallback.*.provider` | Registered Provider used for delegation. |
| **Subagents** (`subagents`) | `roles.*.fallback.*.model` | Provider model identifier. |
| **Subagents** (`subagents`) | `roles.*.fallback.*.effort` | Provider-specific effort setting. |
| **Subagents** (`subagents`) | `force_subagent_model` | Claude Code global subagent model override, or off. |
| **T3** (`t3`) | `default_thread_env_mode` | Default environment mode for new T3 threads. |
| **T3** (`t3`) | `driver_order` | Ordered T3 provider drivers. |
| **T3** (`t3`) | `models` | Curated Automation model choices and effort defaults. |
| **T3** (`t3`) | `models.*.provider` | Configured provider value. |
| **T3** (`t3`) | `models.*.model` | Configured model value. |
| **T3** (`t3`) | `models.*.label` | Configured label value. |
| **T3** (`t3`) | `models.*.option_key` | Configured option key value. |
| **T3** (`t3`) | `models.*.options` | Configured options value. |
| **T3** (`t3`) | `models.*.default_option` | Configured default option value. |
| **T3** (`t3`) | `favorites` | Models starred in the T3 Code model menu of a new sandbox. |
| **T3** (`t3`) | `favorites.*.provider` | T3 provider instance, such as opencode. |
| **T3** (`t3`) | `favorites.*.model` | Model identifier as T3 lists it, such as opencode-go/deepseek-v4.1-flash. |
| **Models** (`models`) | `builder` | Maintainer-curated Builder model catalog. |
| **Models** (`models`) | `builder.*.provider` | Configured provider value. |
| **Models** (`models`) | `builder.*.model` | Configured model value. |
| **Models** (`models`) | `builder.*.label` | Configured label value. |
| **Models** (`models`) | `builder.*.is_default` | Configured is default value. |
| **Models** (`models`) | `builder.*.thought_levels` | Configured thought levels value. |
| **Models** (`models`) | `builder.*.thought_levels.*.id` | Configured id value. |
| **Models** (`models`) | `builder.*.thought_levels.*.label` | Configured label value. |
| **Models** (`models`) | `builder.*.default_thought_level` | Configured default thought level value. |
| **Models** (`models`) | `writing` | Writing Model catalog entries. |
| **Models** (`models`) | `writing.*.id` | Configured id value. |
| **Models** (`models`) | `writing.*.provider` | Configured provider value. |
| **Models** (`models`) | `writing.*.model` | Configured model value. |
| **Models** (`models`) | `writing.*.label` | Configured label value. |
| **Models** (`models`) | `writing.*.options` | Configured options value. |
| **Models** (`models`) | `writing.*.options.*.id` | Configured id value. |
| **Models** (`models`) | `writing.*.options.*.value` | Configured value value. |
| **Writing Model** (`writing_model`) | `selected` | ID of the selected Writing Model catalog entry. |
| **Fallback** (`fallback`) | `enabled` | Configured enabled value. |
| **Fallback** (`fallback`) | `rules` | Configured rules value. |
| **Fallback** (`fallback`) | `rules.*.provider` | Configured provider value. |
| **Fallback** (`fallback`) | `rules.*.model` | Configured model value. |
| **Fallback** (`fallback`) | `rules.*.sequence` | Configured sequence value. |
| **Fallback** (`fallback`) | `rules.*.sequence.*.provider` | Configured provider value. |
| **Fallback** (`fallback`) | `rules.*.sequence.*.instance_id` | Configured instance id value. |
| **Fallback** (`fallback`) | `rules.*.sequence.*.model` | Configured model value. |
| **Fallback** (`fallback`) | `rules.*.sequence.*.options` | Configured options value. |
| **Prompts** (`prompts`) | `work_on_issues_template` | Work on Issues Template used by the Builder. |
| **Prompts** (`prompts`) | `issue_improvement_prompt` | Editorial prompt used to improve GitHub issues. |
| **OpenCode** (`opencode`) | `settings` | Non-secret OpenCode MCP and formatter settings. |
<!-- /generated:orchestration-sections -->

### Delegated tasks in T3 Code

Native subagents (Codex `spawn_agent`, Claude Code `Agent`) follow the compiled settings above. T3's `delegate_task` is a separate path that starts a new T3 thread. Its provider, model, effort, fallback and native-role policy comes from the Orchestration Spec's `subagents` section; it does not inherit a native subagent default merely because the caller uses that provider.

Factory therefore installs one short instruction per provider, before services start and on snapshot restores. Each tells the agent to pass an explicit `target` when the user has not named a model or provider:

| Parent | Compiled instruction file | Policy source |
| --- | --- | --- |
| Codex | `developer_instructions` in `/etc/codex/config.toml` | The Orchestration Spec `subagents.roles` registry |
| Claude Code | `/etc/claude-code/CLAUDE.md` | The Orchestration Spec `subagents.roles` registry |

A model or provider you name always wins. The compiled instruction values follow the current spec, rather than a copied table in this guide. The instruction is advisory: the agent must follow it, so it is not enforced the way native subagent settings are. Nothing is written to Codex or Claude Sign-in volumes, and T3 itself is unchanged. Start a new session after applying changed files in a running sandbox.

Claude Code's `CLAUDE_CODE_SUBAGENT_MODEL` value is supplied through `/etc/claude-code/managed-settings.json` using Claude Code's managed `env` settings. Managed settings take precedence over the container's process environment, so exporting `CLAUDE_CODE_SUBAGENT_MODEL` in a sandbox shell does not override the Factory value. Configure the policy in the Orchestration Spec's `subagents.force_subagent_model` field (`off` disables the forced model).

Automation Runs receive the compiled agent files at run start through read-only mounts. If the Factory Backend cannot supply the effective Orchestration Spec, the run fails rather than falling back to a baked copy.

### Provider Sign-ins

Saved provider logins are managed in **Factory Dashboard → Providers**, a page with one tab per Provider selected by `/providers?provider=codex|claude|antigravity|opencode` (default `codex`). Each saved login is a **Sign-in**; the word "profile" always means a **Modal Profile**. Several Sign-ins can belong to one Provider Account and then share its quota. The Codex and Claude tabs manage A/B/C Sign-ins for the Modal Profile selected in the header, which is hidden on the host-wide Antigravity and OpenCode tabs. The old `/codex-profiles`, `/claude-profiles`, and `/antigravity-profiles` routes were removed without redirects, so update any bookmarks. See [ADR 0125](../adr/0125-merge-provider-sign-ins-into-providers.md).

### Codex Sign-ins

On a Factory Host or Local Factory the Codex Sign-in Pool is on by default under the prefix `factory-codex` in the selected Modal workspace and environment; the prefix is a Host Configuration setting, imported once from `CODEX_PROFILE_VOLUME_PREFIX` so an existing host keeps its Volumes, and editable under **Providers → Codex → Advanced** only until the first Sign-in exists (after that the backend refuses a change, because it would orphan the Volumes that hold the Sign-ins). A local CLI launch without `--remote` uses a pool only when `CODEX_PROFILE_VOLUME_PREFIX` is set. Only A/C are eligible for sandbox attachment; B is reserved for the Quota Refresher. The launcher creates volumes with suffixes `-a`, `-b`, and `-c`. `--testing` launches use the same pool and Sandbox Claims as any other launch. Earlier releases used separate `test-<prefix>-a/b/c` volumes; they are no longer used and can be deleted manually. Sign-in allocation is serialized by the Factory Backend for both dashboard and current CLI launches. A running sandbox keeps its assigned Codex Sign-in until Modal reports that the sandbox has exited.

Open **Factory Dashboard → Providers → Codex** (`/providers?provider=codex`), select the destination **Modal Profile** in the header, and verify the displayed environment and volume prefix. Choose **Login** or **Re-login** on A, B, or C, open the OpenAI link, and enter the displayed one-time code. Device-code login must be enabled in your ChatGPT security settings or workspace permissions. The page reports **Sign-in saved** only after the credentials reach the selected persistent volume.

Login is blocked while the Sign-in has an active or unknown sandbox owner, is being used by the Quota Refresher, or already has a login reservation. Pending attempts resume on page refresh or return, have a **Cancel login** action, and expire within 15 minutes including startup. Failed, cancelled, or expired authentication leaves any previously saved credentials intact. The displayed account and last-login metadata come from successful dashboard sign-ins; older Sign-ins can show **Unknown**. Credential presence does not establish current provider validity.

Local CLI launches with a configured Sign-in Pool must supply `MODAL_SANDBOX_ENDPOINT_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD`, with the same `CODEX_PROFILE_VOLUME_PREFIX` as the backend. The current launcher reserves A/C through the authenticated backend before mounting a volume and verifies the returned volume identity. A failed or ambiguous reservation is not bypassed. If both A/C are busy, existing sandbox launch behavior allows local sign-in without an attached shared Sign-in.

Deploy the updated backend and update all CLI launchers before using dashboard login; older independent allocators must not coexist with the new login reservations. The Basic-authenticated administrative routes are `/api/codex-admin` (pool status), `/{label}/login` (start/resume), `/{label}/login/{attempt_id}/cancel` (cancel), `/{label}/refresh` (release a stale **Sandbox Claim**), and `/sandbox/reserve`, `/sandbox/bind`, and `/sandbox/release` (CLI allocation, recording the created sandbox, and giving a failed launch's claim back). The existing signed Bearer `/api/codex/profiles` endpoint remains read-only and does not authorize these routes.

If a credential upload response is lost, the Sign-in stays reserved until the authority confirms the exact saved credential digest. An unconfirmed save appears as **unknown** and cannot be bypassed by starting another login. Refresh the page to reconcile a completed save; an unresolved storage failure needs operator investigation before the Sign-in can be reused.

- `codexprofile current` prints the Codex Sign-in attached to this sandbox.
- `codexprofile login` starts device sign-in for this sandbox and saves the session on its assigned volume. With no attached Codex Sign-in, the login is local to the sandbox.
- `codexprofile status` shows the local login and which sandbox owns each Codex Sign-in if pool-wide status is configured. A saved login indicates a credential file is present. If the session stops working, sign in again from the sandbox holding that session, or release that sandbox and use dashboard Re-login. An unknown owner keeps the Codex Sign-in unavailable until the launcher can verify its last sandbox.

For pool-wide status, set the HTTPS `MODAL_SANDBOX_ENDPOINT_URL`. The status secret is generated by the Factory Backend on first use and stored write-only (an existing `CODEX_STATUS_SECRET` is imported once), so nothing else is configured; `modal-sandbox --remote` does not read it. In a Local Factory there is no HTTPS endpoint, so `codexprofile status` reports that pool status needs a public endpoint and Providers says so. The launch host gives the sandbox a credential that only grants access to the Codex Sign-in status endpoint.

### Claude Sign-ins

On a Factory Host or Local Factory the Claude Sign-in Pool is on by default under the prefix `factory-claude` in the selected Modal workspace and environment; the prefix is a Host Configuration setting, imported once from `CLAUDE_PROFILE_VOLUME_PREFIX` so an existing host keeps its Volumes, and editable under **Providers → Claude → Advanced** only until the first Sign-in exists. A local CLI launch without `--remote` uses a pool only when `CLAUDE_PROFILE_VOLUME_PREFIX` is set. Only A/C are eligible for sandbox attachment; B is reserved for the Quota Refresher. The launcher creates volumes with suffixes `-a`, `-b`, and `-c`. `--testing` launches use the same pool and Sandbox Claims as any other launch. Earlier releases used separate `test-<prefix>-a/b/c` volumes; they are no longer used and can be deleted manually. Each sandbox mounts the `/claude-home` subdirectory at `/root/.claude-profile` (`CLAUDE_CONFIG_DIR`) so single-use rotating OAuth refresh tokens are never shared concurrently across running sandboxes.

Open **Factory Dashboard → Providers → Claude** (`/providers?provider=claude`), select the destination **Modal Profile**, and verify the environment and volume prefix. Choose **Login** or **Re-login** on A, B, or C, open the Anthropic OAuth link, authorize, and paste the returned `code#state` back into the Sign-in card. The Factory Backend verifies the state, exchanges the PKCE code for `.credentials.json` + `.claude.json` (`0600`), verifies authentication with `claude auth status`, and writes both files atomically to the Sign-in volume. OAuth access and refresh tokens stay out of dashboard responses and SQLite state; the backend stores temporary PKCE state and the verifier in SQLite so pending attempts survive restarts.

Local CLI launches with `CLAUDE_PROFILE_VOLUME_PREFIX` configured must also supply `MODAL_SANDBOX_ENDPOINT_URL`, `WEB_UI_USERNAME`, and `WEB_UI_PASSWORD` so `modal-sandbox` reserves A/C through `POST /api/claude-admin/sandbox/reserve`, then records the created sandbox through `/sandbox/bind` or gives the claim back through `/sandbox/release`. Deploy the Factory Backend first, then its ingress (`modal-sandbox infra dashboard` re-renders Caddy), then upgrade CLIs: an older backend or ingress answers 404 to `bind` and `release`, which the launcher logs and tolerates. If A/C are both occupied, T3 sandboxes still start with Claude Code enabled using sandbox-local `none (manual sign-in)` state. Inside a sandbox, run `claudeprofile current`, `claudeprofile login`, or `claudeprofile status` (backed by a generated status secret and signed Bearer tokens against `/api/claude/profiles`). See [ADR 0113](../adr/0113-dashboard-claude-profile-login.md).

### Antigravity Sign-ins

Open **Factory Dashboard → Providers → Antigravity** (`/providers?provider=antigravity`) to add a named Google Sign-in. Choose **Sign in with Google**, open the authorization link, and paste either the authorization code or the final `https://antigravity.google/oauth-callback` URL into the Sign-in card. Factory uses the pinned native CLI's PKCE flow in an isolated temporary directory, verifies the saved credentials and Google identity, and persists them on the Factory Host. Login does not send a model request or depend on the quota endpoint.

The same collection serves every Modal Profile and environment. Fresh Dashboard, Builder, and CLI `--remote` T3 launches receive every signed-in Antigravity Sign-in as a separate provider choice. The Quota Refresher and Issue Draft Writing Model use the same host collection, without an exclusive B Sign-in or Sandbox Claims. Ordinary local CLI launches keep their local environment configuration. Existing sandboxes and snapshot behavior are not migrated.

The pinned CLI's published OAuth client is a repository constant (`sandboxes/shared/antigravity_client.py`), so there is nothing to configure before logging in. Factory checks the client binding and refuses mismatched credentials. At host startup, existing `ANTIGRAVITY_TOKENS` entries import once, preserving their names and provider IDs. Invalid or colliding entries must be corrected before import can complete. After import, the database is authoritative even when every Sign-in has been removed; changing the old environment variable does not modify saved host Sign-ins. Back up `factory.db` with the same care as other host-held credentials.

**Rename** changes the display name while preserving provider identity and quota cooldown history. Sign-ins appear in priority order (`Primary`, `Secondary`, `Tertiary`, …); **Set primary** promotes another Sign-in to first priority for new launches and host operations. **Sign in again** must use the same Google account; use **Add sign-in** for a different identity. Factory rejects duplicate Google accounts. Imported identities are verified from their current credentials before replacement; an imported entry whose credentials expired before identity verification must be explicitly removed and added anew. **Remove** forgets the Sign-in from Factory without revoking Google authorization elsewhere or modifying existing sandbox credential copies.

Pending attempts survive page navigation, offer **Cancel login**, and expire after 15 minutes. A backend restart interrupts pending attempts and requires a new login, while existing saved credentials remain intact. Failed, cancelled, expired, duplicate, or mismatched re-login leaves the previous saved sign-in in place. Revoked refresh credentials show **Sign-in required** rather than deleting the Sign-in. Temporary provider errors and quota failures are reported separately. Ordinary sandbox creation can continue with a visible warning; Builder or host operations requiring an unavailable Antigravity sign-in fail with an actionable message rather than switching providers or models.

### OpenCode Sign-in

Open **Factory Dashboard → Providers → OpenCode** (`/providers?provider=opencode`) to save the OpenCode Go API key. The OpenCode Sign-in is a saved API key, not a browser login. Paste the key and save it. Factory verifies the key through OpenCode's usage endpoint without sending a model request, and stores it on the Factory Host only after verification succeeds. A rejected key, or a key without an active OpenCode Go subscription, leaves the previous saved key in place and is reported as Sign-in required. The card shows a masked hint of the last four characters, the verification status, and when the key was last checked; the key itself is never displayed again. Re-check verifies the saved key again, and a transient OpenCode or network failure leaves the saved key unchanged. Remove forgets the key locally; it does not revoke the key at OpenCode.

The OpenCode Sign-in is host-wide. It has no Modal Profile selection and no A/B/C slots, and concurrent Development Sandboxes can share it. Fresh Dashboard, Builder, and CLI `--remote` T3 launches receive the key from the Factory Host's private store, not from the environment. `OPENCODE_GO_API_KEY` is imported once as a seed, the first time the store is read with no OpenCode record; after that the store is authoritative, so removing the Sign-in is not undone by a restart while the variable is still set. When the store is empty, fresh launches omit the key, log that OpenCode sign-in is required, and continue. Local CLI launches keep using `OPENCODE_GO_API_KEY`. Existing sandboxes and snapshot restores are unchanged.

The Quota Refresher also uses this Sign-in. It reads OpenCode's usage endpoint on every run to show the five-hour, weekly, and monthly windows on the **Quotas** tab, with no model request, and, only when the OpenCode Ping Setting is on, sends a minimal non-streaming request to the paid Go model `mimo-v2.6-flash` to start an unused five-hour window. Because there is one key and no Sandbox Claim, the OpenCode allowance is shared with live sandboxes, and a ping spends real allowance that they could have used. See [Quota Refresher](#quota-refresher).

OpenCode's rejection responses, quota numbers, and pings are verified only with synthetic responses, because no live OpenCode Go subscription was available. See [ADR 0126](../adr/0126-factory-dashboard-opencode-sign-in.md).

### Sandbox Claims

A **Sandbox Claim** ties Codex or Claude Sign-in A or C to the Development Sandbox using it. Only a verifiably running sandbox makes the Sign-in **in use**. If the recorded sandbox cannot be found, the Sign-in shows **reserving** while a launch reserved it within the last five minutes and **stale** afterwards; if Modal cannot verify the sandbox at all, it shows **unknown**. Every state other than **available** blocks login and new launches.

A launch that fails before its sandbox exists releases its own claim immediately, so only a crashed launch or a deleted sandbox leaves a claim behind. For those, the **Codex** and **Claude** tabs of **Providers** offer **Refresh claim** on A and C. It looks up the recorded sandbox and clears the claim only when that sandbox is absent or has terminated. The claim is kept, with the reason shown, when:

- the sandbox is still running;
- a launch reserved the Sign-in within the last five minutes and its sandbox does not exist yet (the card shows when it can be cleared);
- Modal cannot confirm the sandbox's state, in which case try again.

B is the Quota Refresher, never holds a Sandbox Claim, and has no refresh control. Refresh is refused while a login or Quota Refresher run holds the Sign-in.

## 2. Headless Chromium & Browser Tooling

Every new Development Sandbox pre-bakes Playwright Chromium (`uvx playwright install --with-deps chromium`) and system browser libraries into the sandbox image layer:
- T3 runs `/opt/t3/t3 browser setup` as part of its image setup.
- Compatible with Playwright and headless browser automation tools inside containers without a display server.
- Separate from `--xfce`, which installs full Google Chrome (`google-chrome-stable`) on desktop VMs (see [ADR 0070](../adr/0070-xfce-desktop-and-chrome-in-vm-sandboxes.md) and [runtimes](../architecture/runtimes.md)).

```bash
modal-sandbox -r my-repo
```


## Quota Refresher

The Factory Dashboard's **Quotas** tab displays the latest separate five-hour and weekly observations for every configured Antigravity Sign-in, Codex Sign-in B, Claude Sign-in B (when `CLAUDE_PROFILE_VOLUME_PREFIX` is configured), and the [OpenCode Sign-in](#opencode-sign-in) when one is saved. The OpenCode row also shows a **Monthly window**, which no other Provider reports. Antigravity pings use `gemini-4-hydrogen-low`; Codex uses an ephemeral request with its default model; Claude uses `claude -p ... --model haiku --no-session-persistence --tools ""` in an isolated temp `CLAUDE_CONFIG_DIR` with fenced credential write-back. OpenCode is observed through its documented usage endpoint without a model request, and its ping is one tiny non-streaming chat completion to the paid Go model `mimo-v2.6-flash` (free models are not usable outside OpenCode and are not known to start the allowance). The factory starts eligible unused windows; it cannot force an active provider window to reset or increase the account's quota.

Only Codex and Claude Sign-ins **A and C** can attach to sandboxes. Sign-in **B** is reserved exclusively for the Quota Refresher. B must have its own saved independent sign-in before quota checks can succeed. Existing sandboxes attached to B must release it before the refresher can use it; rollout does not stop those sandboxes automatically. Multiple Sign-ins under the same Provider Account share its quota; do not copy rotating credentials between Sign-ins.

An in-process timer in the Factory Backend wakes every five minutes (wall-clock multiples of five). The Factory Backend starts a scheduled run only when the **Ping Interval** has elapsed since the last scheduled run; a tick that is not due answers `skipped: not_due` and creates no run or history entry. Each scheduled run observes quotas for every Sign-in and then evaluates eligibility for pings. A ping requires weekly remaining quota at least 3% (for OpenCode, weekly and monthly remaining quota both at least 3%), five-hour remaining quota exactly 100%, and an absent/expired reset timestamp or more than 4h58m until reset. Other active windows are skipped. This is an unstarted-window heuristic, not a provider guarantee. Each Sign-in has a durable five-hour cooldown after a ping attempt, including an uncertain/failed request, preventing duplicate spending.

The controls live in the **Quota Refresher** section of Factory Settings (`/settings`), saved with their own **Save** button, separate from the Factory Settings Save:

- **Ping Settings**: one switch each for Codex, Claude, Antigravity, and OpenCode pings. A Provider whose Ping Setting is off is still observed on every run, but its Sign-ins receive no Quota Pings, including on manual runs; its rows show `ping_disabled`. The OpenCode Ping Setting governs the OpenCode Sign-in: an OpenCode ping is a real request that spends OpenCode Go allowance, so the switch carries a caution in Settings. With the switch on, the OpenCode Sign-in is pinged only when its five-hour window is unused and at least 3% of both its weekly and monthly windows remain; otherwise the row shows `monthly_below_3_percent` or one of the other skip actions.
- **Ping Interval**: how often scheduled runs occur, 5 to 360 minutes in steps of 5 (default 30). A change takes effect at the next five-minute tick.
- **No-ping Period**: a daily period (default 00:00 to 06:00 in `Asia/Kolkata`) in a chosen timezone, which can wrap midnight. Scheduled runs inside it still observe quotas but send no pings, and their rows show `no_ping_period`.

The Quotas tab shows the saved settings read-only, with a **Change in Settings** link and the next scheduled run time. Stored settings from before this change migrate automatically: a refresher that was paused starts with all four Ping Settings off, and anything else starts with all four on. The weekly 3% guard is fixed and is not a setting.

**Check Quotas** fetches numbers without sending a prompt, for OpenCode as well. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting, the unused five-hour window, the weekly guard, and cooldowns. Missing, malformed or failed quota reads produce a visible per-Sign-in error and prevent pings; weekly values are never substituted for five-hour values. Recent runs appear as a responsive card grid, retain every run (including skips) from the past 72 hours, and fetch 20 runs per page. Expired history is hidden by read-only requests and deleted during scheduled run updates. A separate log on the Quotas tab records the last 10 changes to the Ping Settings, Ping Interval, and No-ping Period with timestamps and a short summary, independently of run retention. Entries from before this change appear as summaries such as "Automatic Refresher turned off". Earlier runs may still show the retired `skipped_quiet_hours` and `skipped_paused` results. See [ADR 0104](../adr/0104-quota-refresher-and-vps-cron.md) and [ADR 0127](../adr/0127-configurable-quota-refresher-settings.md).

After a successful Quota Ping, a missing provider reset time shows **Ping sent; reset pending**. The worker publishes that observation and rechecks quota after waits of 15, 30, 60, and 120 seconds, stopping as soon as a reset is reported or the run approaches its time budget. These follow-up reads send no further pings. If a reset is still absent, the result remains pending until a later quota check confirms it; reset times are never inferred from the ping timestamp. The durable five-hour duplicate-ping cooldown is preserved.
