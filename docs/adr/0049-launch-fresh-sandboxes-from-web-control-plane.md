# Launch Fresh Sandboxes from Control Plane Web UI

**Status**: Accepted (Amends [ADR 0029](0029-constant-modal-app-and-named-sandboxes.md), the retired hosted sandbox control-plane record (formerly ADR 0040), [ADR 0045](0045-sandbox-runner-web-ui-and-snapshot-registry.md), and [ADR 0046](0046-retire-local-web-ui-and-enforce-basic-auth.md); amended by [ADR 0161](0161-sandbox-tooling-follows-the-target-repository.md))

We introduce the capability to launch fresh sandboxes—both Repository Sandboxes and Standalone Sandboxes—directly through the Modal Sandbox Runner Control Plane Web UI (`sandbox/static/index.html`) backed by an authenticated REST endpoint (`POST /api/sandboxes` in `sandbox/web.py`).

## Context

Prior to this change, the Control Plane Web UI supported listing running sandboxes, terminating active sandboxes, capturing filesystem snapshots, and launching sandboxes from existing snapshot images (`POST /api/snapshots/{image_id}/launch`). However, launching fresh sandboxes required accessing the host terminal CLI (`sandbox/main.py`) or invoking the machine-to-machine headless API (`POST /launch`) using Bearer token authentication.

Per ADR 0025, machine-to-machine endpoints (`POST /launch`, `POST /snapshot`) use Bearer tokens (`MODAL_SANDBOX_AUTH_TOKEN`), while browser-based interactions on the Web UI use HTTP Basic Authentication (`WEB_UI_USERNAME`, `WEB_UI_PASSWORD`). Because no browser-authenticated endpoint existed for provisioning fresh sandboxes, operators managing sandboxes strictly through the web dashboard could not launch new workspaces without switching to a terminal or managing manual Bearer authorization headers.

## Decisions

1. **Authenticated REST Endpoint for Fresh Sandboxes (`sandbox/web.py`)**:
   - Expose `POST /api/sandboxes` mounted on the Web UI router and protected by HTTP Basic Authentication (`check_authentication`).
   - Define `FreshSandboxLaunchPayload` supporting both `mode="repo"` and `mode="standalone"`.
   - Validate input constraints:
     - `mode="repo"`: requires non-empty `repo` parameter.
     - `mode="standalone"`: requires non-empty `name` parameter.
   - Delegate provisioning directly to `sandbox.core.launch_sandbox()` and resolve workspace profiles via `sandbox.profiles.get_client_for_profile()`.
   - Return standard `LaunchResponse` containing connection metadata, SSH command, and agent URLs.

2. **Unified Launch Dialog in Web Dashboard (`sandbox/static/index.html`)**:
   - Add a primary `+ Launch Sandbox` action button in the Sandboxes tab header toolbar adjacent to the quick filter search input.
   - Provide a segmented mode switcher at the top of the modal between **Repository Sandbox** and **Standalone Sandbox**:
     - **Repository Mode**: displays `Target Repository` (`-r/--repo`, required), `Git Branch` (`-b`, default `main`), `App Name` (optional, auto-derived from repo slug if blank), `--testing` org checkbox, and `--full-clone` toggle.
     - **Standalone Mode**: displays `Sandbox App Name` (`--name`, required) for booting clean workspaces with an empty repository initialized at `/root/<name>`.
   - Provide shared options across both modes:
     - **Workspace Profile**: dropdown pre-selected to the currently active navbar profile (or active default if "All Profiles" is selected).
     - **Runtime Mode**: Linux VM Sandbox mode checkbox with memory input in GB (defaulting to 1 GB when enabled; Standard container runtime when unchecked).
     - **Integrated Tooling**: checkboxes for T3 Code Server (default enabled), OpenCode, Antigravity CLI, and Modal SDK tooling.
     - **Cloudflare Ingress**: enabled by default (`no_cloudflare=False`).

3. **Post-Launch Connection Details Feedback**:
   - On successful fresh launch, reuse the existing Connection Details dialog (`resultModalOpen`), presenting the live Sandbox ID, App Name, full SSH command snippet with copy button, and direct T3 Code Server and OpenCode URLs.
   - Dismissing the modal automatically refreshes the Sandboxes list.

## Consequences

- Operators can launch fresh repository-backed and standalone sandboxes entirely within the Web Dashboard across all configured Modal workspace profiles.
- Strict separation of authentication schemes (ADR 0025) is maintained: Web UI endpoints use HTTP Basic Auth, while headless machine-to-machine routes retain Bearer token authentication.
- All Python modules remain strictly under the universal <= 500 lines physical budget ratchet (ADR 0027 / AGENTS.md).

## Amendment (2026-12-24): static index path does not exist

`sandbox/static/index.html` (cited in the opening paragraph and in Decisions item 2) is not in the tree: `sandboxes/sandbox/static/` does not exist. `GET /` in `sandboxes/sandbox/web.py` serves a minimal status page, not a static file. [ADR 0096](0096-nextjs-sandbox-dashboard-and-bff.md) retired the legacy page, and the historical-path note in the [ADR index](index.md) applies to the citation. Those citations are kept as historical text. The decision text is unchanged.
