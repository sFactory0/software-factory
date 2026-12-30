# AI Developer Tooling

Modal Sandboxes provide pre-configured integrations for autonomous coding agent harnesses and browser automation tools, consolidated under **T3 Code** ([ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

## Integrated Tooling Matrix

| Tool | CLI Flag | Port / Ingress | Description |
| :--- | :--- | :--- | :--- |
| **T3 Code** | Always included | Port `3775` (Encrypted Tunnel) | Visual coding agent harness with terminal, file editor, worktree orchestration, and mobile pairing QR. Orchestrates the configured Antigravity, OpenCode, Codex, and Claude Code providers. |
| **T3 Code browser** | Always included | Local Headless | T3 Code's own headless Chromium for the `preview_*` tools, set up by `/opt/t3/t3 browser setup`. Playwright runs from its companion image in a temporary Docker container when needed (ADR 0231). Full Google Chrome is installed separately by `--xfce`. |

---

## Sandbox Orientation Report

Every Development Sandbox built from the current image installs `check-software-factory`, linked as `check-sf` ([ADR 0190](../adr/0190-sandbox-context-is-read-once-from-local-evidence.md)). It answers "where am I, which code am I running, and what belongs to this environment?" without changing anything:

```bash
check-sf              # provenance summary and the GitHub comparison URL (unchanged)
check-sf --context    # launch, repository, Python, preview, credentials, and persistence
check-sf --json       # the same report as machine-readable JSON
check-modal           # the Python environment the current worktree selects
```

The report starts from the **Workstation Context** (`/etc/factory/workstation.json`, or `WORKSTATION_CONTEXT_FILE`) so its kind, isolation, capabilities, and access come from [ADR 0189](../adr/0189-workstation-context-and-openshell-sandboxes.md). It also reports the launch-time CPU and memory the sandbox was created with: a Modal sandbox's request floor, its hard limit, and its elastic burst. `/proc/meminfo` may show less than the burst limit, so read the hard limit from this report rather than from `/proc/meminfo`. A value the launch cannot report is shown as unknown. It distinguishes the **Sandbox Virtualenv** at the main checkout from the **Worktree Virtualenv** the current T3 conversation edits, and shows both Git revisions. It reads the launch record at `/etc/software-factory-version.json`, the nearest `.venv` above the working directory (stopping at the repository boundary), the preview port, and the T3 Usage Persistence boundary. It never runs `repo-bootstrap`, never creates a virtualenv, and makes no external request; only a loopback connection checks whether the preview port is listening.

Credential entries show names, `set`/`unset`, and the owning surface, never values. When a launch receives a value from **Factory Settings → Connections**, the launcher adds the non-secret `FACTORY_CREDENTIAL_SOURCES` map; a rejected Resource Plane token then points back to the saved connection and says to relaunch, instead of suggesting a manual `.env` edit. Plain `modal-sandbox doctor credentials` uses the same distinction when it can see it.

Unknown facts are printed under **Unknowns** rather than guessed. A missing launch record, a checkout outside Git, or an old record without `target_dir` appears there. A Filesystem Snapshot captured before this tool was staged keeps its older `check-sf`; the new report is available in shells from images built after the change.

### View context in the Factory Dashboard

On the Sandboxes page, each running Modal and Docker Cloud sandbox has a **View context** action (`GET /api/sandboxes/{id}/context`); Docker Cloud sandboxes are read through their Docker exec ([ADR 0210](../adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)). It shows what that sandbox holds now: the installed `workstation.json` and `workstation.md` (`/etc/factory/` on Modal; `/sandbox/.config/software-factory/` in Docker Cloud); the Workstation Context block in each managed agent instruction file (`/etc/claude-code/CLAUDE.md` and `/etc/codex/config.toml` on Modal; `/sandbox/.claude/CLAUDE.md` and `/sandbox/.codex/AGENTS.md` in Docker Cloud), marked as matching, differing from, or missing relative to the stored context; and this report, run as `check-sf --context --json` from the sandbox's main checkout. It is read again on **Refresh** and is never polled. Nothing is written in the sandbox. A sandbox launched before these files were written shows them as not installed. OpenShell and Trusted Device sandboxes do not offer the action.

## 1. T3 Code Server

Every new Development Sandbox includes the T3 Code server:
- Starts the T3 Code server (`t3 serve`) on internal port `3775`.
- Defaults new threads to isolated Git worktrees (`"defaultThreadEnvMode": "worktree"` in `/root/.t3/userdata/settings.json` when unset, and in the repository's root `t3.json`).
- Ships T3 Code's Auto-settle off: when the Orchestration Spec's `t3.auto_settle` is present, its values fill `sidebarAutoSettleAfterDays`, `sidebarAutoSettleOnMerge`, and `sidebarAutoSettleKeepPullRequests` in a new or restored sandbox. A value already saved in `settings.json` wins, and omitting `t3.auto_settle` leaves T3 Code's own defaults (7 days and settle on merge).
- Stars the Orchestration Spec's `t3.favorites` entries in the T3 Code model menu when a new sandbox has no saved Favorites. A restored sandbox keeps the Favorites already saved in its `settings.json`.
- Uses `/root/.t3-storage` synced with the Factory Host (`<state_root>/t3-usage/`) over writer-scoped HTTPS credentials (`T3_USAGE_URL`, `T3_USAGE_TOKEN`, `T3_USAGE_WRITER_ID`) and synchronizes usage records only: per-writer usage-cache deltas, slim Antigravity usage data, and per-writer OpenCode databases. Claude/Codex transcripts and Antigravity message content are not copied. `--testing` launches synchronize usage too, so their quota is counted; a snapshot without T3 synchronizes nothing. Arbitrary repository files and worktrees require Git or filesystem snapshots.
- Generates an encrypted pairing URL and prints an ASCII QR code in your terminal on launch.
- Scan the QR code or click the pairing URL to connect your desktop app, browser, or mobile device directly to the sandbox.

```bash
modal-sandbox -r my-repo
```

### Integrated Providers in T3 Code

The sandbox automatically provisions provider backends:
- **Antigravity Provider**: Official Antigravity CLI runtime staged under `/root/.t3/tools/antigravity-acp/linux-x64`; startup configures Sign-ins from `ANTIGRAVITY_TOKENS`. The older PAR runtime is historical (see [ADR 0076](../adr/0076-t3-code-v0-1-11-and-official-antigravity-cli-runtime.md)).
- **OpenCode Provider**: Pre-baked `/root/.opencode/bin/opencode` binary with configuration and the OpenCode Go, Exa, and Context7 keys injected into `~/.config/opencode/opencode.env`. Fresh hosted launches and snapshot restores take the current values from [OpenCode credentials](#opencode-credentials) on the Factory Host; local CLI launches use `OPENCODE_GO_API_KEY`, `EXA_API_KEY`, and `CONTEXT7_API_KEY`.
- **Codex Provider**: Pre-installed Codex CLI on newly built T3 images. Use `codexprofile login` to sign in through ChatGPT. Factory compiles Codex's native subagent defaults from the [Orchestration Spec](#orchestration-spec); see [Codex subagent configuration](#codex-subagent-configuration) and [Delegated tasks](#delegated-tasks-in-t3-code).
- **Claude Provider**: Pre-installed Claude Code CLI (`@anthropic-ai/claude-code`) on newly built T3 images. Use **Factory Dashboard → Settings → Providers → Claude** or `claudeprofile login` to sign in. Claude's subagent model policy is compiled from the [Orchestration Spec](#orchestration-spec) into `/etc/claude-code/managed-settings.json`; delegated T3 tasks are covered separately in [Delegated tasks](#delegated-tasks-in-t3-code).
- **Writing Model**: One model, chosen in **Factory Dashboard → Settings → General** from the Orchestration Spec's Writing Model catalog (edited in that section's Writing Model card), is selected in T3 Code as both `sourceControlWriterModelSelection` and `textGenerationModelSelection` (pull request text, commit messages, branch names). The spec supplies the catalog, selected entry and provider options, with per-option provider readiness (`provider_ready`, `provider_detail`); there is no fallback. After T3 is ready the launcher applies the saved model (`shared/writing_model.py`) on fresh launches and snapshot resumes, overwriting T3's selection; it is applied only where usable (a sandbox that holds a signed-in Codex or Claude Sign-in, an authenticated Antigravity account, or an enabled OpenCode provider), otherwise T3's selection is left unchanged and the launch log says why. **Apply to running sandboxes** patches `settings.json` in running sandboxes, relying on T3's settings file watcher. See [ADR 0115](../adr/0115-unified-writing-model-and-default-repository.md).
- **Developer Command Utilities**: System-wide `codexprofile` and `claudeprofile` are available in `/usr/local/bin`.

> [!NOTE]
> Standalone launch flags (`--agy`, `--opencode`, `--pi`, `--herdr`) have been retired in favor of native T3 Code orchestration (see [ADR 0075](../adr/0075-retire-herdr-pi-opencode-agy-in-favor-of-t3.md)).

---

### Shared Agent Skills

**Shared Agent Skills** are installed globally in each Development Sandbox at `.agents/skills/`. Their runtime home is `skills/` in the GitHub `config` repository, managed from the Factory Dashboard **Skills** page (`/skills`) as described in [ADR 0253](../adr/0253-shared-agent-skills-live-in-the-config-repository.md). The public `sandboxes/shared/skills/` tree is the **Built-in Default** and one-time seed: when `skills/` is absent, the Factory Backend seeds it once from the public blueprint in one atomic commit and later public-default edits never overwrite it. The Dashboard validates every commit (required `SKILL.md` with matching `name` and non-empty `description`, Claude/Codex user-only flag parity, relative link resolution inside `skills/`, and no instruction to invoke a user-only skill), commits one skill's text-file changes atomically with stale-head protection, and requires a verified GitHub Organization Connection whose installation includes the `config` repository.

Every fresh Modal, OpenShell and Docker Cloud launch reads and validates `config/skills/` host-side before creating its sandbox and injects the bundle at `.agents/skills/` before T3 or other agent services start. On a Factory Host or Local Factory it uses the GitHub Organization Connection runtime installation token with no PAT fallback; off-host direct local CLI launches use `GH_TOKEN`/`GH_ORG_NAME` from the environment or `.env`, or the `gh` CLI, and still fail closed when unconfigured. An unreadable, missing or invalid bundle fails the launch before sandbox creation with an error naming the `config` repository, the `skills/` path and the GitHub connection check. No config-repository credential enters the sandbox. Running sandboxes are unchanged; relaunch fresh to pick up a committed skill. A Modal launch from a Filesystem Snapshot skips injection and keeps the skills captured in that snapshot; OpenShell and Docker Cloud snapshots remain unsupported. Commit validation is baseline-aware, so an invalid stored bundle can be repaired one skill per atomic commit from `/skills`, provided each commit leaves the changed skill valid and introduces no new errors anywhere in the bundle; unrelated pre-existing errors may remain until repaired.

### Skill discovery in the composer

The `$` picker lists skills from the selected Provider for the thread's current workspace; it does not scan `.agents/skills` itself. In the pinned T3 Code 0.1.15, T3 Code keeps the Provider's skill list for each workspace for five minutes and refreshes it when you type after the snapshot expires.

OpenCode discovers a new worktree's skills lazily. If the picker shows only OpenCode's built-in skills (`OpenCode`, `Report`, and `Browser`) and omits repository skills such as `.agents/skills/align-design`, open `$` and type again after the scan finishes; the picker refreshes it. **Restart agent session** reloads the agent's skill list, but not the composer's per-workspace snapshot, so it does not by itself repopulate the `$` picker.

### Persistence and connection settings

T3 uses port `3775`, the sandbox instance name as its SSH alias, and Factory Host `t3-usage/` persistence for usage records only. These are fixed launch settings, and `--testing` launches sync usage like any other launch ([snapshots](../architecture/snapshots.md#persistent-volumes)). Codex Sign-ins are configured independently. See [ADR 0156](../adr/0156-the-t3-code-persistent-storage-volume-keeps-usage-records-not-conversations.md) and [ADR 0169](../adr/0169-t3-usage-records-stored-on-factory-host.md).

### Changing the pinned T3 version

The T3 version and SHA-256 are pinned in `sandboxes/shared/image/manifest.yaml` under `versions` and exposed as `T3_VERSION`, `T3_TAR_URL`, and `T3_SHA256` by `sandboxes/shared/image/_versions.py` (see [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md) and [ADR 0162](../adr/0162-the-sandbox-image-is-declared-in-one-manifest.md)). Before changing them, make sure no sandbox is running and run `modal-sandbox t3-usage compact` on the Factory Host (or `POST /api/t3-usage/compact`). This merges same-version usage-cache deltas into the base cache and deletes the compacted deltas. Then update the pin; T3's own cache migration can carry the history across versions.

### Codex subagent configuration

Every Factory launch compiles the effective Orchestration Spec into factory-managed `/etc/codex/config.toml` before sandbox services start, including launches from older Filesystem Snapshots. The Orchestration Spec declares no factory-wide Subagent Model: the compiled file has no `[agents]` table and no delegation instruction for an ordinary launch, so native Codex subagents and T3 `delegate_task` children inherit the caller's model.  See [Codex configuration precedence](https://learn.chatgpt.com/docs/config-file/config-basic#configuration-precedence) and [subagent settings](https://learn.chatgpt.com/docs/agent-configuration/subagents).

Factory owns this system configuration file and replaces it on each launch. Codex Sign-ins and their credentials are not modified. Changes to the spec reach new Factory Dashboard launches after saving; reconnecting to an already running sandbox does not rerun provisioning. Use **Apply to running sandboxes** in **Workspace → General** to write the compiled files to running sandboxes, then start a new Codex session for session-scoped changes.

### Orchestration Spec

The operator-editable Orchestration Spec is managed across **Factory Dashboard → Settings**: **Workspace → General** edits the Writing Model selection, Thinking Effort, and Writing Model catalog; **Workspace → OpenCode** edits non-secret OpenCode settings; and **Workspace → Orchestration** edits the structured T3 defaults and the advanced whole-spec Raw YAML editor. The Python section registry is the source for its section shape and for this generated field catalog. The Factory Backend validates the saved YAML and compiles it into sandbox configuration files; sandboxes do not parse the YAML.

Saving changes the defaults used by future launches. **Apply to running sandboxes** in **Workspace → General** reports a result for each sandbox, including which files were applied and whether a new session, relaunch, or new sandbox is needed. T3 defaults are read when a sandbox starts, so an applied `/run/factory/t3-defaults.json` is reported under `needs_new_sandbox`.

<!-- generated:orchestration-sections - edit the registry, then run python -m sandbox.docgen -->
| Section | Field | Description |
| --- | --- | --- |
| **T3** (`t3`) | `default_thread_env_mode` | Default environment mode for new T3 threads. |
| **T3** (`t3`) | `auto_settle` | T3 Code's automatic settling of inactive and merged sidebar threads. Omit it to leave T3 Code's own defaults (7 days and settle on merge). |
| **T3** (`t3`) | `auto_settle.inactive_days` | Days without activity before a sidebar thread settles automatically; null never settles inactive threads. |
| **T3** (`t3`) | `auto_settle.on_merge` | Settle a thread when its pull request merges. |
| **T3** (`t3`) | `auto_settle.keep_pull_requests` | While inactivity settling is on, keep threads that have a pull request. |
| **T3** (`t3`) | `favorites` | Models starred in the T3 Code model menu of a new sandbox. |
| **T3** (`t3`) | `favorites.*.provider` | T3 provider instance, such as opencode. |
| **T3** (`t3`) | `favorites.*.model` | Model identifier as T3 lists it, such as opencode-go/deepseek-v4.1-flash. |
| **Models** (`models`) | `writing` | Writing Model catalog entries. |
| **Models** (`models`) | `writing.*.id` | Configured id value. |
| **Models** (`models`) | `writing.*.provider` | Configured provider value. |
| **Models** (`models`) | `writing.*.model` | Configured model value. |
| **Models** (`models`) | `writing.*.label` | Configured label value. |
| **Models** (`models`) | `writing.*.option_key` | Configured option key value. |
| **Models** (`models`) | `writing.*.efforts` | Configured efforts value. |
| **Models** (`models`) | `writing.*.default_effort` | Configured default effort value. |
| **Models** (`models`) | `writing.*.options` | Configured options value. |
| **Models** (`models`) | `writing.*.options.*.id` | Configured id value. |
| **Models** (`models`) | `writing.*.options.*.value` | Configured value value. |
| **Writing Model** (`writing_model`) | `selected` | ID of the selected Writing Model catalog entry. |
| **Writing Model** (`writing_model`) | `effort` | Thinking effort for the selected Writing Model. |
| **OpenCode** (`opencode`) | `settings` | Non-secret OpenCode MCP and formatter settings. |
<!-- /generated:orchestration-sections -->

The Built-in Default sets OpenCode's `formatter` setting to `false`, disabling all built-in and inherited formatters for every file type.

### Testing the Factory Dashboard as an agent

An Admin Sandbox can check the Factory Dashboard in the T3 Code shared browser without holding the dashboard's Basic Auth password ([ADR 0232](../adr/0232-agent-sessions-for-autonomous-factory-dashboard-testing.md)). Run `modal-sandbox agent-session start` in the sandbox; it uses the delivered Factory Host SSH connection to create an Agent Workflow and prints JSON containing a one-time `login_url`. Open that URL in the shared browser, then run `modal-sandbox agent-session end <workflow_id>` when the test completes or is cancelled. Sessions expire after 30 minutes, renew automatically while the dashboard is open only within the workflow deadline (at most eight hours), and are revoked by `end`. The command never reads or prints `WEB_UI_USERNAME` or `WEB_UI_PASSWORD`, and operator confirmations still apply. The Workstation Context lists this path when the launch delivered `factory_host=available`.

### Delegated tasks in T3 Code

Native subagents (Codex `spawn_agent`, Claude Code `Agent`) are left to their harness defaults. T3's `delegate_task` is a separate path that starts a new T3 thread; without an explicit `target` the child inherits the caller's model. A model or provider the user names always wins.

Factory installs no per-provider delegation instruction: `/etc/codex/config.toml` has no `[agents]` table, and `/etc/claude-code/CLAUDE.md` records only that children inherit the caller's model. Nothing is written to a saved Codex or Claude Sign-in, and T3 itself is unchanged. Start a new session after applying changed files in a running sandbox.

Claude Code's `CLAUDE_CODE_SUBAGENT_MODEL` value is supplied through `/etc/claude-code/managed-settings.json` using Claude Code's managed `env` settings. Managed settings take precedence over the container's process environment. Launches compile an empty `env`.

### Provider Sign-ins

Saved provider logins are managed in **Factory Dashboard → Settings → Providers**, which has one tab per Provider, selected by `/settings?section=providers&provider=codex|claude|antigravity|opencode` (default `codex`). Each tab lists the Provider's **Provider Accounts** as cards. A card is one external identity, a ChatGPT account, an Anthropic subscription, or a Google account, named by that identity once it is known. A card holds **Sign-ins**. Codex and Claude cards hold one or more exclusive Sign-ins, named Sign-in 1, Sign-in 2, and so on. Antigravity and OpenCode cards hold exactly one shared Sign-in. The word "profile" always means a **Modal Profile**.

Every Sign-in is held on the Factory Host. A sandbox, the Quota Refresher, or a short host-side refresh uses a Sign-in only through a lease, and an exclusive Sign-in serves one lease at a time. Sign-ins are host-wide, so the Provider tabs show no Modal Profile selector. Every backend, including Modal, stages an exclusive Sign-in's `0600` credential files directly inside the sandbox at its primary and numbered account homes; no Modal working Volume is mounted. Controlled termination reads the latest files back before removing the sandbox and releases leases only after the stop is confirmed.

A local CLI `--snapshot ... --terminate` or `manage_sandboxes.py --terminate` delegates that controlled termination to the configured Factory Backend when Sign-in coordination is configured, so backend-owned leases settle against the host store. A Modal timeout, crash, or external stop leaves the lease as a held **Unknown Sign-in**, and any rotation since launch may require signing in again. A snapshot restore strips copied Codex and Claude credential files from primary and numbered homes before startup, though the snapshot image retains their raw bytes until deleted. See [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md), which supersedes the storage decisions of [ADR 0204](../adr/0204-provider-sign-ins-share-one-lifecycle-and-storage-contract.md).

Card actions are **Add account**, which creates a card with its first Sign-in and starts that Sign-in's login; **Rename**; **Set primary**, which moves the card to the front of automatic selection; and **Remove**. Sign-in actions are **Sign in** or **Sign in again** (login), **Add sign-in** (exclusive Sign-ins, once the card has an identity), **Rename**, **Remove**, **Recover** (only when a Sign-in is unknown), and **Check** (where the Provider has a check). Sign-in states shown are Ready, Not signed in, Signing in, Sign-in required, Unknown (held), Removal pending, In use by a consumer (exclusive), and Shared by N consumers (shared). See [Sign-in leases and removal](#sign-in-leases-and-removal).

**Automatic** selection picks the first eligible Sign-in of the Provider, ordered by its card's primary rank and then by creation order. The launch forms branch on the Provider Registry's sharing mode. Exclusive Providers (Codex and Claude) show **Automatic** (default) and **Select accounts**, with the reason each account is not eligible, and Select accounts requires at least one checked Provider Account. Shared Providers (Antigravity and OpenCode) show account checkboxes directly, with every eligible account pre-checked in account order and ineligible accounts visible, disabled, and unchecked with their reason; they have no Automatic or Select accounts radios. **Launch Sandbox** stays disabled while eligibility loads or fails, and operator checkbox edits survive **Refresh sign-ins** and HTTP 409 refusals. The launch leases one eligible Sign-in from each checked account, in account order, and each checked account becomes its own T3 provider entry, so threads and delegates can use the accounts at the same time. The first checked account in account order is the primary: it takes the default entry, the default CLI home, and the Writing Model. A checked account that cannot be leased stops the launch before any sandbox exists and keeps the selections on the form. An Exclusive Provider with no eligible Sign-in under Automatic proceeds with that Provider disabled in T3 Code (`enabled: false`) and the reason in the launch log, so it is not offered in the model menu or favorites and no provider-setup prompt is shown; the Codex and Claude CLIs stay installed and `setupMode` stays managed, so an operator can turn a Provider on manually in T3 Settings until the next start. Startup always applies the launch attachment result and overwrites any saved `enabled: true`, including on snapshot restore; favorites for disabled Codex and Claude instances are removed, and attaching an eligible Sign-in makes the Provider appear again. A Shared Provider with zero checked accounts or a hidden empty Shared Provider continues on manual sign-in as before; the Shared case sends explicit `none`, records reason `not_selected`, and logs `none (not_selected)`. Sign-ins on one card authenticate the same identity and share its quota.

### Codex Sign-ins

Open **Factory Dashboard → Settings → Providers → Codex** (`/settings?section=providers&provider=codex`) and choose **Add account**. Codex uses an OpenAI device-code login, so the page shows a verification link and a one-time code. Device-code login must be enabled in your ChatGPT security settings or workspace permissions. An attempt succeeds only after the credentials are verified and saved on the Factory Host.

A duplicate ChatGPT account is refused. A new login on an existing Sign-in, or a new Sign-in added to a card, must sign in to the card's account once the card has one; a different account is refused and the previous credentials stay in place. Login is blocked while the Sign-in is in use by a sandbox or the Quota Refresher, and while it is held. A pending attempt resumes on page refresh or return, has a **Cancel sign-in** action, and expires within 15 minutes. A failed, cancelled, or expired login leaves the previous credentials intact.

If a save cannot be confirmed, for example because a response was lost, the Sign-in becomes **Unknown (held)** and cannot be bypassed by starting another login. Recover it after confirming that the sandbox that held it is gone.

- `codexprofile current` prints the Codex Sign-in leased to this sandbox, if there is one.
- `codexprofile login` starts device sign-in for this sandbox. The session is saved in the sandbox's staged credential files, which are saved back to the Factory Host on controlled termination. With no leased Codex Sign-in, the login stays local to the sandbox.
- `codexprofile status` shows the local login. A saved login indicates that a credential file is present. If the session stops working, sign in again from the sandbox that holds it, or use **Sign in again** on the card.

### Trusted Devices on another T3 Code computer

**Factory Dashboard → Settings → Devices** gives a computer that runs its own T3 Code Server — such as a spare workstation at home — the same Factory Host SSH access as an Admin Sandbox, plus Factory-brokered GitHub Organization Connection access, without storing a broad GitHub token on that computer. It is separate from Device Sign-ins: a Trusted Device can reach the Factory Host and fetch short-lived GitHub tokens through the Factory, while a Device Sign-in manages a Codex login on that computer (ADR 0219).

#### Join and scan Tailscale

The **Tailscale network** card is the preferred way to find a device. It signs the Factory Host in to your tailnet and scans the host's own netmap; Factory stores no auth key or Tailscale API client.

1. If Tailscale is missing, press **Install Tailscale on Factory Host**. Then press **Sign in with Tailscale**. Factory runs `tailscale up` over the saved Factory Host connection, reads the browser login link, and shows **Sign in to Tailscale**. Sign in, approve the machine if your tailnet requires device approval, then press **Check Factory Host**. The node key stays on the Factory Host; Factory only sees the host's status.
2. A tailnet tag is optional but strongly recommended. Enter a tag such as `tag:factory-host` before signing in; it must already exist in your policy's `tagOwners`. A tagged host does not expire by default and is not treated as one of your personal devices. An untagged host still works, but Tailscale's default allow-all policy lets it reach your other devices, including phones. The card warns about this and offers a copyable scoped-grant policy that limits the host to `tag:trusted-device` on the T3 origin port, adds an SSH grant for the pairing command, and lets your own tailnet devices open a generated T3Code link on the same port. Replace the default allow-all rule; grants add to ACLs and do not override them. To add a tag to an already-connected host, tag it on the Machines page and press **Check Factory Host**. See [ADR 0205](../adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md).
3. Press **Scan devices**. The list comes from `tailscale status --json` on the Factory Host: each visible peer's name, operating system, owner, tags, Tailscale addresses, last-seen time, key expiry, and whether the host sees a direct or relayed path. A scoped policy intentionally hides personal devices from the scan. Pending-approval and shared-in devices are not listed. Scanning grants no access. A device already connected as a Trusted Device is marked connected, and the Factory Host itself cannot be connected.
4. Press **Connect** on an online device and confirm the operating-system user that runs T3 Code. Factory uses Tailscale SSH to run `t3 pair` as that user, moves the 24-hour Pairing URL to the device's verified Tailscale IPv4 address, and consumes it itself. Tag the device `tag:trusted-device` in the Tailscale admin console, enable Tailscale SSH (`sudo tailscale set --ssh`), permit the Factory Host in the tailnet policy, make the `t3` CLI available to that user, and let T3 Code accept LAN and tailnet connections (`t3 up --lan`, or start `t3 serve --lan`). The existing probe, compatibility checks, and **Install access** confirmation then run unchanged. See [ADR 0205](../adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md).
5. After installing access, press **T3Code** on the device card to mint a separate single-use 24-hour Pairing URL for your own T3 client. Factory asks the device through its saved T3 session and builds the link from the device's stored origin; the link is shown for copying, never saved in `factory.db`, and can be regenerated on demand.

The **Advanced: use an auth key instead** disclosure keeps the old one-off auth-key join for tagged or automated enrollment; the key is sent over SSH standard input and is never stored. **Check Factory Host** re-reads the host's node state. The connected view shows the host's tags and node-key expiry. Tailscale can improve responsiveness when it establishes a direct path and uses an encrypted relay otherwise, but it does not raise either machine's internet bandwidth.

#### Add a device manually (fallback)

Use this path when the device cannot run Tailscale SSH or the `t3` CLI, or when it is not in the scanned tailnet.

1. Create a single-use, 24-hour **Pairing URL** in T3 Code on the computer. The Factory Backend must be able to reach its origin, so a private `localhost` URL pasted into a remote dashboard will not work; use the computer's public T3 address or hosted Pairing URL. A computer on the same Tailscale tailnet as the Factory Host may instead use its Tailscale IPv4 address over `http://` (`100.64.0.0/10`, not a domain name); Factory first checks that the Factory Host reaches that address through Tailscale, using its saved connection, and refuses the URL with the interface it would use otherwise. See [ADR 0186](../adr/0186-trusted-devices-reach-the-factory-host-and-github.md).
2. Paste the Pairing URL under **Settings → Devices → Add a device manually** and press **Connect device**. Factory exchanges the link once, reads the device's T3 environment, and probes the computer's tools. The device must run the pinned T3 Code version and provide `curl`, `openssl`, `ssh-keygen`, `ssh`, and `git`. If a check fails, fix the device and create a new Pairing URL, because the first one was consumed.
3. Review the named computer and the two access rows: **Factory Host SSH** for the saved `user@host:port`, and **GitHub** for the connected organization. Press **Install access**. The computer generates its own SSH and encryption keys; Factory adds the SSH public key to the Factory Host's `authorized_keys` and sends an HTTPS format 2 bundle encrypted to the computer's key containing the Factory Host connection, confirmed host key, organization, and a device-bound client token — never a GitHub token or App private key. Reusable credentials are never sent through T3 terminal input.
4. **Test access** runs an SSH check through the new `factory-host` alias and a GitHub check that fetches a short-lived installation token via the installed agent. **Refresh access** refreshes the encrypted bundle and installed agent, re-adds the device key to the Factory Host, and re-applies the host pin and organization; the agent removes any legacy saved GitHub token or git credential-store file. **Test access**, **Refresh access**, and **Install access**'s post-install check refuse an agent whose reported device identity belongs to another Factory and show it as **Agent bound to another Factory**; remove the device and add it again from this Factory. **Remove installed access** deletes the managed SSH and git configuration from the computer, removes its key from the Factory Host, and deletes the record.

Installation writes only managed blocks and files: `~/.ssh/software-factory_id_ed25519`, a `Host factory-host` block in `~/.ssh/config`, `~/.ssh/software-factory_known_hosts`, `~/.config/software-factory/` (device token and encryption key, no GitHub token or git credential store), managed login-profile startup that obtains a transient `GH_TOKEN` from the installed agent, and `~/.local/bin/software-factory-device`. A fresh T3 conversation uses `git` through the credential helper and `ssh factory-host`; the helper and new login terminals fetch short-lived GitHub installation tokens from the Factory Host using the bound client token and cache them only in memory.

An offline computer keeps its record with a redacted error and a retry action. Removal is cleanup, not revocation: it deletes installed SSH/git configuration, the device token, and cached in-memory tokens, while the shared Factory Host connection, T3 Connect account, and Factory-wide GitHub Organization Connection remain. Reconnect or remove the GitHub Organization Connection in Settings → Connections if access must stop working elsewhere. The device's T3 session also remains until it expires or is revoked on that computer. Trusted Devices support Linux and macOS; Windows-native T3 Code is not supported (WSL works as a Linux device). Automatic Connect requires the Tailscale SSH server, so it is limited to Linux and the open-source macOS `tailscaled` variant; other devices use the manual Pairing URL fallback. See [ADR 0186](../adr/0186-trusted-devices-reach-the-factory-host-and-github.md), [ADR 0205](../adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md), and [ADR 0219](../adr/0219-github-organization-connection-replaces-runtime-pats.md).

### Device Sign-ins on non-Modal T3 hosts

The Factory Backend needs Node.js 22+ for its T3 transport; the Factory Host image includes Node.js 24.

Open **Factory Dashboard → Settings → Providers → Codex → Device Sign-ins** to manage Codex on a laptop, workstation, or other non-Modal machine running a T3 Code Server. Device Sign-ins are outside the Sign-in store and independent of any Modal Profile. Several Device Sign-ins may use the same ChatGPT Provider Account and share that account's quota.

1. Sign into the Factory Dashboard's shared T3 Connect account if needed, then discover its hosts in Device Sign-ins. Select the intended host by its name and environment ID. The host must be running T3 Code and reachable through T3 Connect.
2. Enroll the selected host. Enrollment grants Factory provider-management access; it does not start a Codex login or enable cross-device agent delegation.
3. If the host requires approval for new clients, Factory shows **Waiting for device approval**. In a trusted T3 app connected to that host, open **Settings → Sharing & access**, check that the approval codes match, and approve Factory. Return to Factory Dashboard and refresh the device. Hosts with approval disabled, or an already approved Factory identity, skip this step.
4. Select a managed Codex instance and start its Sign-in. Existing manual Codex CLI instances are not converted; configure a managed ChatGPT connection in the target's T3 Providers settings if none is available. Open the authorization link and sign in on OpenAI's page. If the remote callback cannot return automatically, paste the final localhost callback URL into the device card to complete the same attempt. Never paste a saved credential file or a reusable token.
5. Confirm the target's reported Sign-in status and account. Navigating away and returning resumes observation of the same attempt. An interrupted, offline, or expired flow is shown for explicit retry; Factory does not queue login starts for offline hosts or silently switch targets.

These use the target's direct **T3-managed ChatGPT connection**, so credentials remain in its T3 secret store. They do not sign the standalone Codex CLI in and do not provide Fast/Ultrafast speed options. Factory stores only its own per-device management access, target identity, and status in protected host state; it does not import the device's provider credentials.

**Replace sign-in** explicitly replaces an existing login and remains available during active Codex work; replacement may interrupt that work. **Sign out of Codex** explicitly removes the selected managed Codex connection's login. **Remove from Factory** immediately erases Factory's saved device access and leaves Codex signed in. When target-side revocation is needed, follow the guidance to that host's T3 **Settings → Sharing & access → T3 Connect devices / Authorized clients**. Factory reports revocation as unverified unless it can verify the external action. Revocation with new-device approval disabled can allow a same-account client to reconnect; T3 may offer to enable approval as part of revocation. These actions do not deregister the host from T3 Connect or change other T3 connections.

Device Sign-in routes use Dashboard Basic Auth under `/api/device-sign-ins`. Factory requests provider-management and provider-discovery read permissions, without shell execution or agent-orchestration access. Cross-device agent work is separately configured through **T3 Settings → Labs → Linked environments**, followed by an explicit link to the destination host. See [ADR 0163](../adr/0163-device-local-codex-sign-ins.md).

### Claude Sign-ins

Open **Factory Dashboard → Settings → Providers → Claude** (`/settings?section=providers&provider=claude`) and choose **Add account**. Open the Anthropic OAuth link, authorize, and paste the returned `code#state` into the card. The Factory Backend verifies the state, exchanges the PKCE code, reads the account email from Anthropic's profile for the new access token, and verifies authentication with `claude auth status`. A login whose profile gives no email fails and keeps the previous credentials. It saves `.credentials.json` and `.claude.json` (`0600`) to the Factory Host only after verification succeeds. OAuth access and refresh tokens stay out of dashboard responses. The backend keeps the PKCE state and verifier only until the attempt ends, so a pending attempt survives a restart.

The same identity rules as Codex apply: a duplicate account is refused, a mismatched account keeps the previous credentials, and a Sign-in in use cannot be signed in again. A Claude card saved without an email shows no identity and cannot add a second Sign-in. **Check** on that card reads the email from the profile of its saved access token, records it on the card, and runs no new login. If Anthropic rejects the saved token, sign in again. A sandbox that leases a Claude Sign-in receives `.credentials.json` and `.claude.json` staged directly inside the sandbox at the Claude config home (`/root/.claude-profile`, `CLAUDE_CONFIG_DIR`) or its numbered account home, so a rotating OAuth refresh token is never used by two sandboxes at once.

Inside a sandbox, `claudeprofile current`, `claudeprofile login`, and `claudeprofile status` work as they do for Codex: `current` names the leased Sign-in, `login` saves to the sandbox's staged credential files, and `status` reports the local login. See the [CLI utility reference](../guides/cli.md#in-sandbox-claude-sign-in-utility) and [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md).

### Antigravity Sign-ins

Open **Factory Dashboard → Settings → Providers → Antigravity** (`/settings?section=providers&provider=antigravity`) and choose **Add account**. Choose **Sign in**, open the Google authorization link, and paste either the authorization code or the final `https://antigravity.google/oauth-callback` URL into the card. Factory uses the pinned native CLI's PKCE flow in an isolated temporary directory, verifies the saved credentials and Google identity, and saves them on the Factory Host. Login does not send a model request or depend on the quota endpoint.

Each Antigravity card holds one shared Sign-in. Every launch and the Quota Refresher can use it at once. A launch receives the credential as its `ANTIGRAVITY_TOKENS` launch environment, a copy that is never saved back; a launch that selects several Antigravity accounts receives one entry per account, and the first selected account is the primary. Shared use across concurrent sandboxes awaits live verification, recorded in [ADR 0214](../adr/0214-sign-ins-are-held-on-the-factory-host-and-leased.md).

The pinned CLI's published OAuth client is a repository constant (`sandboxes/shared/antigravity_client.py`), so there is nothing to configure before logging in. Factory checks the client binding and refuses mismatched credentials. At host startup, existing `ANTIGRAVITY_TOKENS` entries import once, preserving their names and provider IDs. Invalid or colliding entries must be corrected before import can complete. After import, the database is authoritative even when every Sign-in has been removed; changing the old environment variable does not modify saved Sign-ins. Back up `factory.db` with the same care as other host-held credentials.

**Rename** changes the display name and keeps the provider identity and quota cooldown history. Cards appear in primary order, and **Set primary** moves a card to the front. **Sign in again** must use the same Google account; use **Add account** for a different identity. Factory rejects duplicate Google accounts. Imported identities are verified from their current credentials before replacement; an imported entry whose credentials expired before identity verification must be removed and added anew. **Remove** forgets the card from Factory without revoking Google authorization elsewhere or changing copies that sandboxes already hold.

Pending attempts survive page navigation, offer **Cancel sign-in**, and expire after 15 minutes. A backend restart interrupts pending attempts and requires a new login, while existing saved credentials remain intact. Failed, cancelled, expired, duplicate, or mismatched re-login leaves the previous saved Sign-in in place. Revoked refresh credentials show **Sign-in required** rather than deleting the Sign-in. Temporary provider errors and quota failures are reported separately. Ordinary sandbox creation can continue with a visible warning; launches and host operations that need one fail with an actionable message rather than switching providers or models.

### OpenCode credentials

Open **Factory Dashboard → Settings → Connections → OpenCode** to manage the host-wide credentials OpenCode uses. The **Settings → Providers → OpenCode** tab links to the same panel.

- **OpenCode Go** is a saved API key, not a browser login. Paste the key and save it. Factory verifies it through OpenCode's usage endpoint without sending a model request, and stores it on the Factory Host only after verification succeeds. A rejected key, or a key without an active OpenCode Go subscription, leaves the previous saved key in place and is reported as Sign-in required. The card shows a masked hint of the last four characters, the verification status, and when the key was last checked; the key itself is never displayed again. Re-check verifies the saved key again, and a transient OpenCode or network failure leaves the saved key unchanged. Remove forgets the key locally; it does not revoke the key at OpenCode.
- **Exa** is the key for native Exa web search. Create a key in the Exa dashboard and paste it here. Factory does not run the Exa MCP server; `websearch` is the only Exa search surface.
- **Context7** is the key for the Context7 MCP server. **Connect Context7** runs a device flow: Factory registers one public OAuth client, shows a one-time code, and saves the API key Context7 returns after approval. A teamspace that refuses API keys needs OAuth, which Factory does not support yet; paste an existing key when its policy allows one.

All three credentials are host-wide and have no Modal Profile selection. The OpenCode Go key is a shared Sign-in, so concurrent Development Sandboxes share it. Fresh Dashboard, CLI `--remote`, and snapshot-restore launches receive the current values from the Factory Host's private store, not from the environment. `OPENCODE_GO_API_KEY`, `EXA_API_KEY`, and `CONTEXT7_API_KEY` are imported once as seeds, the first time each key is read with no stored record; after that the store is authoritative, so removing one is not undone by a restart while the variable is still set. The pre-start installer rewrites `~/.config/opencode/opencode.env` from the launch environment, so a removed key cannot return from a snapshot copy. When OpenCode Go is empty, launches omit it, log that OpenCode sign-in is required, and continue. Local CLI launches keep using the environment. A running sandbox keeps the credentials it started with.

The Quota Refresher also uses this Sign-in. It reads OpenCode's usage endpoint on every run to show the five-hour, weekly, and monthly windows on the **Quotas** tab, with no model request, and, only when the OpenCode Ping Setting is on, sends a minimal non-streaming request to the paid Go model `mimo-v2.6-flash` to start an unused five-hour window. Because the key is a shared Sign-in, the OpenCode allowance is shared with live sandboxes, and a ping spends real allowance that they could have used. See [Quota Refresher](#quota-refresher).

OpenCode's rejection responses, quota numbers, and pings are verified only with synthetic responses, because no live OpenCode Go subscription was available. See [ADR 0126](../adr/0126-factory-dashboard-opencode-sign-in.md).

### Sign-in leases and removal

A **Sign-in lease** is one consumer's bounded use of a Sign-in. An exclusive Sign-in (Codex and Claude) serves one active lease at a time, and its card shows **In use by** the consumer's label while the lease is active. A shared Sign-in (Antigravity and OpenCode) can serve many leases, and its card shows **Shared by N consumers**. A lease ends when its consumer releases it: a sandbox when it is confirmed stopped and its refreshed credential is saved back, and the Quota Refresher or a host-side refresh when its work finishes. A launch that fails before its sandbox exists releases its leases at once.

When a lease's end cannot be confirmed, because a save or a stop is unconfirmed, the lease becomes **held** and its exclusive Sign-in becomes **Unknown (held)**. An exclusive lease that runs past its time limit also becomes held and is never reused silently. An unknown Sign-in is unavailable until an operator selects **Recover** after confirming that the sandbox or run is gone. Recovery clears the held lease. The stored copy may be older than the copy the consumer had, and the interface warns about this. An expired shared lease is dropped and logged.

**Remove** on a Sign-in or card marks it **Removal pending** at once, so no new lease is granted. The Sign-in is deleted when its last active or held lease ends, and removing the last Sign-in of an exclusive card removes the card. The interface states that removal waits for active sandboxes and runs to finish, and that removing does not revoke the provider's access. Removal does not revoke the provider's authorization, so the same account can be added again.

## 2. Browser Testing: T3 Code Browser & Playwright Image

Every new Development Sandbox has the T3 Code browser ready at launch. The environment image carries its system libraries, T3 runs `/opt/t3/t3 browser setup` as part of its image setup, and agents drive it with the `preview_*` tools.

Playwright is not in the environment image. Its companion image, `docker.io/<namespace>/software-factory-playwright:playwright-<fingerprint>`, carries Playwright, its matching Chromium, and the libraries Chromium needs ([ADR 0231](../adr/0231-playwright-runs-from-a-companion-image.md)). An agent runs it as a temporary Docker container with the workspace mounted, only when the T3 Code browser cannot meet a testing requirement and Docker is available. The Workstation Context gives the reference and the command. Sandboxes without Docker (Modal gVisor, OpenShell, Docker Cloud) report the image as unavailable.

- Separate from `--xfce`, which installs full Google Chrome (`google-chrome-stable`) on desktop VMs (see [ADR 0070](../adr/0070-xfce-desktop-and-chrome-in-vm-sandboxes.md) and [runtimes](../architecture/runtimes.md)).

```bash
modal-sandbox -r my-repo
```


## Quota Refresher

The Factory Dashboard's **Quotas** tab displays the latest separate five-hour and weekly observations for every configured Antigravity Sign-in, for one eligible Sign-in of each Codex and Claude Provider Account, and for the [OpenCode credentials](#opencode-credentials) when one is saved. The OpenCode row also shows a **Monthly window**, which no other Provider reports. Antigravity pings use `gemini-4-hydrogen-low`; Codex uses an ephemeral request with its default model; Claude uses `claude -p ... --model haiku --no-session-persistence --tools ""` in an isolated temp `CLAUDE_CONFIG_DIR` with fenced credential write-back. OpenCode is observed through its documented usage endpoint without a model request, and its ping is one tiny non-streaming chat completion to the paid Go model `mimo-v2.6-flash` (free models are not usable outside OpenCode and are not known to start the allowance). The factory starts eligible unused windows; it cannot force an active provider window to reset or increase the account's quota.

Codex and Claude Sign-ins are exclusive. For each run, the Quota Refresher takes an exclusive [Sign-in lease](#sign-in-leases-and-removal) on one eligible Sign-in of each Provider Account. When no Sign-in of an account is eligible, the refresher skips that account and logs the reasons, and no Sign-in is reserved for it. Multiple Sign-ins under the same Provider Account share its quota; do not copy rotating credentials between Sign-ins.

An in-process timer in the Factory Backend wakes every five minutes (wall-clock multiples of five). The Factory Backend starts a scheduled run only when the **Ping Interval** has elapsed since the last scheduled run; a tick that is not due answers `skipped: not_due` and creates no run or history entry. Each scheduled run observes quotas for every Sign-in and then evaluates eligibility for pings. A ping requires weekly remaining quota at least 3% (for OpenCode, weekly and monthly remaining quota both at least 3%), five-hour remaining quota exactly 100%, and an absent/expired reset timestamp or more than 4h58m until reset. Other active windows are skipped. This is an unstarted-window heuristic, not a provider guarantee. Each Sign-in has a durable five-hour cooldown after a ping attempt, including an uncertain/failed request, preventing duplicate spending.

The controls live in the **Quota Refresher** section of Factory Settings (`/settings`), saved with their own **Save** button, separate from the Factory Settings Save:

- **Ping Settings**: one switch each for Codex, Claude, Antigravity, and OpenCode pings. A Provider whose Ping Setting is off is still observed on every run, but its Sign-ins receive no Quota Pings, including on manual runs; its rows show `ping_disabled`. The OpenCode Ping Setting governs the OpenCode Sign-in: an OpenCode ping is a real request that spends OpenCode Go allowance, so the switch carries a caution in Settings. With the switch on, the OpenCode Sign-in is pinged only when its five-hour window is unused and at least 3% of both its weekly and monthly windows remain; otherwise the row shows `monthly_below_3_percent` or one of the other skip actions.
- **Ping Interval**: how often scheduled runs occur, 5 to 360 minutes in steps of 5 (default 30). A change takes effect at the next five-minute tick.
- **No-ping Period**: a daily period (default 00:00 to 06:00 in `Asia/Kolkata`) in a chosen timezone, which can wrap midnight. Scheduled runs inside it still observe quotas but send no pings, and their rows show `no_ping_period`.

The Quotas tab shows the saved settings read-only, with a **Change in Settings** link and the next scheduled run time. Stored settings from before this change migrate automatically: a refresher that was paused starts with all four Ping Settings off, and anything else starts with all four on. The weekly 3% guard is fixed and is not a setting.

**Check Quotas** fetches numbers without sending a prompt, for OpenCode as well. **Run Refresher Now** bypasses the No-ping Period but still honors each Provider's Ping Setting, the unused five-hour window, the weekly guard, and cooldowns. Missing, malformed or failed quota reads produce a visible per-Sign-in error and prevent pings; weekly values are never substituted for five-hour values. Recent runs appear as a responsive card grid, retain every run (including skips) from the past 48 hours, and fetch 3 runs per page. Expired history is hidden by read-only requests without committing a write and deleted on the next mutating quota-state write (saving policy, claiming or finishing a run, or recording an observation); ping reservations leave history untouched. A separate log on the Quotas tab records the last 10 changes to the Ping Settings, Ping Interval, and No-ping Period with timestamps and a short summary, independently of run retention. Entries from before this change appear as summaries such as "Automatic Refresher turned off". Earlier runs may still show the retired `skipped_quiet_hours` and `skipped_paused` results. See [ADR 0104](../adr/0104-quota-refresher-and-vps-cron.md) and [ADR 0127](../adr/0127-configurable-quota-refresher-settings.md).

After a successful Quota Ping, a missing provider reset time shows **Ping sent; reset pending**. The worker publishes that observation and rechecks quota after waits of 15, 30, 60, and 120 seconds, stopping as soon as a reset is reported or the run approaches its time budget. These follow-up reads send no further pings. If a reset is still absent, the result remains pending until a later quota check confirms it; reset times are never inferred from the ping timestamp. The durable five-hour duplicate-ping cooldown is preserved.
