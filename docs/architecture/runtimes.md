# Execution Runtimes: Modal, Docker Cloud, and OpenShell

Development Sandboxes support two Modal runtimes — Standard Sandbox and VM Sandbox — the OpenShell Sandbox Backend on a qualified Trusted Device, and the Docker Cloud Sandbox Backend on Docker's Agentic Platform. Every new launch includes T3 Code; a restore from an older snapshot without T3 preserves that image and reports T3 as absent in the launch log. Standalone Sandbox describes the initial repository setup and is independent of the runtime choice. A Standalone Sandbox starts without a selected Target Repository. Any running Development Sandbox with a T3 Code Server can host several T3 conversations, which share its resources and lifetime. See [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md), [ADR 0189](../adr/0189-workstation-context-and-openshell-sandboxes.md), and [ADR 0210](../adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md).

## Runtime Comparison

| Dimension | Standard Sandbox | VM Sandbox (`--vm`) | XFCE Desktop Sandbox (`--xfce`) |
| :--- | :--- | :--- | :--- |
| **Modal Runtime** | gVisor Container (`runtime="gvisor"`) | Stable VM (`runtime="vm"`) | Stable VM (`runtime="vm"`) |
| **CLI Flag** | Default | `--vm` | `--xfce` (implies `--vm`) |
| **Docker-in-Docker** | No (restricted permissions) | **Yes** (dockerd pre-configured) | **Yes** (dockerd pre-configured) |
| **Kernel Privileges** | Restricted container namespace | Full Linux kernel privileges | Full Linux kernel privileges |
| **CPU and RAM Configuration** | Burstable `(128, limit)` MiB with `0.125` to `limit` CPU; the limit defaults to 8 CPU and 16 GiB and is set per type under Host Defaults → Sandbox resources | Same as Standard, with its own saved limit under Host Defaults | Same as VM Sandbox |
| **Display Server** | None (headless) | None (headless) | **X11 Display :1 (TigerVNC + noVNC)** |
| **Desktop / Browser** | T3 Code browser ready at launch; Playwright image unavailable (no Docker) | T3 Code browser ready at launch; Playwright image runs in a temporary Docker container (ADR 0231) | **XFCE 4 Desktop + Google Chrome** |
| **Workstation Context resources** | Reports the request (0.125 CPU, 128 MiB), the saved hard limit, and the elastic burst; `/proc/meminfo` may show less than the burst limit | Same as Standard | Same as Standard |
| **Swapfile Support** | Disabled | Automatically allocated | Automatically allocated |
| **Best For** | Python apps, web APIs, scripts, AI agents | Docker compose, integration tests, custom daemons | Visual E2E testing, browser UI debugging, web desktop |

### OpenShell on a Trusted Device

`--backend openshell --backend-device <id-or-name>` runs an OpenShell Development Sandbox with its Docker driver on a Linux x86_64 Trusted Device. It runs the same published OCI image built from [`manifest.yaml`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/image/manifest.yaml) as a Modal sandbox, which the **Development Sandbox Environment Image** workflow publishes ahead of use to the one public Docker Hub repository (`docker.io/<namespace>/software-factory-environment`) under its `env-<fingerprint>` tag. Every backend resolves that tag anonymously on Docker Hub and pulls the image by digest, so a launch never builds one and refuses when the image for its revision is not yet published ([ADR 0201](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0201-one-published-environment-image-for-all-development-sandboxes.md), [ADR 0221](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0221-docker-hub-is-the-only-published-environment-image-registry.md)). A launch, its complete redacted log, and cancellation use Tailscale SSH from the Factory Host, so they do not depend on the parent device's T3 server ([ADR 0205](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0205-trusted-devices-connect-and-run-commands-over-tailscale.md)). The sandbox starts T3 Code as its user, and reports the parent device in the Workstation Context. Provider access matches Modal: Antigravity accounts and the OpenCode Go, Exa, and Context7 keys arrive from the Factory Host, and the launch leases an eligible Sign-in for Codex and Claude (automatic, or the one named), stages it over stdin, and saves rotated credentials after a confirmed delete; without an eligible Sign-in, that Provider is disabled in T3 Code ([ADR 0206](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md)). The policy in [`openshell-policy.yaml`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/openshell-policy.yaml) allows GitHub, package registries, the model/tool endpoints the manifest CLIs use, the Codex, Claude, and Antigravity executables, and the Claude and Google OAuth token hosts; general browsing stays denied until the policy is extended. Docker-in-sandbox, VM, XFCE, React Native, SOPS, snapshots, ARM64, and MicroVMs are outside its initial scope and are refused rather than silently dropped. Factory Settings → Devices shows whether a device is ready: Linux x86_64, a running Docker daemon, the OpenShell CLI, Landlock, and Tailscale SSH.

The Workstation Context of an OpenShell sandbox reports the `--cpu` and `--memory` limits its launch set from Host Defaults. A limit that is not saved adds no flag, so the device or gateway default applies, and the context reports that limit as unknown; no burst is claimed.

### Docker Cloud Sandboxes

`--backend docker` launches a Development Sandbox managed by Docker's Agentic Platform, with no Trusted Device. It pulls the same published OCI image by digest for `linux/amd64` and starts T3 Code, so the repository checkout, T3 access, status, the durable redacted transcript, cancellation, and termination are the same surfaces the other backends expose ([ADR 0210](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md)). The Development Sandbox Environment Image is published directly to one public Docker Hub repository (`docker.io/<namespace>/software-factory-environment`) and every backend resolves the same digest there ([ADR 0221](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0221-docker-hub-is-the-only-published-environment-image-registry.md)). The Factory Host authenticates through one **Docker Connection** saved under **Factory Settings → Connections**: it refreshes that session for the Docker Cloud API only and never delivers it to the sandbox; the connection holds no registry publishing credential. Docker's Cloud Sandboxes REST API is experimental, so a change there can refuse a launch; the backend reports the refusal and does not fall back to another backend. Provider access uses the same Provider Plan as OpenShell ([ADR 0206](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0206-openshell-sandboxes-attach-provider-credentials-through-a-provider-plan.md)), and a repository launch receives the same repository-scoped GitHub App capability. A Docker Cloud Sandbox has a fixed 24-hour lifetime: Docker deletes it at the deadline, the Dashboard states the time before launch and while it runs, there is no renewal, and unpushed files are lost. A launch picks one of Docker Cloud's named CPU and memory pairs with `--docker-size micro|small|medium|large|xl` or the saved **Docker Cloud size** Host Default; the built-in default is `medium` (4 CPU / 8 GiB), the supported size for complete `pnpm check` and Next.js builds, while `small` (2 CPU / 4 GiB) can OOM-kill builds (exit 137). All five named sizes remain selectable, and a running sandbox keeps the size it started with. VM, XFCE, React Native, SOPS, Modal Profiles, snapshots, pause and resume, local Docker sandboxes, and cross-backend migration are outside this scope and are refused rather than silently dropped.

The Workstation Context of a Docker Cloud sandbox reports the size the launch chose with its CPU and memory limits; the request is unknown and no burst is claimed.

## Preinstalled tooling

The Shared Base Image and its optional layers are declared in [`sandboxes/shared/image/manifest.yaml`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/image/manifest.yaml). Edit the manifest and run `python -m sandbox.docgen`; the test suite fails when this table is stale.

**Shared Agent Skills** are no longer baked into the environment image or its fingerprint. On a fresh Modal, OpenShell or Docker Cloud launch the Factory Backend reads and validates `skills/` from the GitHub `config` repository host-side before creating the sandbox, then injects the files at `.agents/skills/` before T3 and agent services start. Unreadable, missing or invalid skills fail the launch before sandbox creation with an error naming the `config` repository, `skills/` path and GitHub connection check. Running sandboxes keep their copy, and a Modal Filesystem Snapshot launch skips injection to keep the skills captured in the snapshot; the public `sandboxes/shared/skills/` tree remains the Built-in Default seed ([ADR 0253](https://github.com/YoungMahesh/software-factory/blob/main/docs/adr/0253-shared-agent-skills-live-in-the-config-repository.md)).

<!-- generated:image-tools - edit the registry, then run python -m sandbox.docgen -->
| Tool | Version | Provided by |
| :--- | :--- | :--- |
| Node.js | `24.24.0` | Node.js release |
| pnpm | `10.31.0` | npm tarball |
| ruff | `0.17.6` | uv tool |
| uv | `0.14.0` | GitHub release |
| SOPS | `v3.13.3` | GitHub release |
| cloudflared | `2026.12.2` | GitHub release |
| yq | `v4.54.3` | GitHub release |
| GitHub CLI | `2.97.0` | GitHub release |
| T3 Code | `0.1.15` | GitHub release |
| Codex CLI | `0.171.0` | npm |
| Claude Code | `2.1.332` | npm |
| OpenCode | `2.6.7` | npm |
| Antigravity | `1.5.29` | Google release |
| Google Chrome | `159.0.8154.112-1` | xfce layer (.deb) |
| Android CMake | `3.22.1` | react_native layer |
| Android NDK | `26.1.10909125` | react_native layer |

The base image also installs these apt packages: `curl`, `git`, `htop`, `jq`, `openssh-server`, `wget`, `docker.io`, `docker-buildx`, `docker-compose-v2`, `unzip`, `ripgrep`, `age`, `tree`, `lsof`, `psmisc`, `fd-find`, `python3`, `python3-pip`, `python3-venv`, `python-is-python3`, `file`, `bsdextrautils`, `bc`, `gettext-base`, `xxd`, `dos2unix`, `zip`, `zstd`, `dnsutils`, `iputils-ping`, `rsync`, `socat`, `strace`, `postgresql-client`, `sqlite3`, `shfmt`, `shellcheck`, `tmux`, `nano`, `libnss3`, `libatk1.0-0t64`, `libatk-bridge2.0-0t64`, `libatspi2.0-0t64`, `libdbus-1-3`, `libx11-6`, `libxcb1`, `libxcomposite1`, `libxdamage1`, `libxext6`, `libxfixes3`, `libxrandr2`, `libxkbcommon0`, `libgbm1`, `libatomic1`, `libasound2t64`, `libexpat1`, `fontconfig`, `fonts-liberation`.

Optional layers declared in the same manifest: `react_native`, `t3_opencode`, `modal_tooling`, `t3_runtime`, `xfce`.
<!-- /generated:image-tools -->

---

## 1. Standard Sandbox

Standard Sandboxes run on Modal's lightweight container runtime. Startup time depends on image caching and repository setup. These sandboxes support:

- Running Python, TypeScript, and Go development tools.
- Hosting web development servers (Next.js, FastAPI, Vite).
- Using T3 Code with Antigravity, OpenCode, and Codex providers.
- Inspecting code with remote SSH shells.

```bash
# Provision a Standard Sandbox
modal-sandbox --name dev-box
```

---

## 2. VM Sandbox (`--vm`)

When `--vm` is specified, the launcher instructs Modal to boot a virtual machine with full kernel isolation (see [ADR 0031](../adr/0031-migrate-vm-runtime-to-modal-stable-runtime.md)).

Key capabilities include:
- **Docker Daemon**: The VM boots with an active Docker daemon. You can run `docker build`, `docker run`, and `docker compose up` directly inside the sandbox.
- **Custom System Daemons**: Run background services and daemons with the VM runtime. Factory startup launches services directly; a full `systemd` boot is not provisioned.
- **Factory Backend Host Service (Factory Host, transition)**: On the Factory Host itself (not inside a Development Sandbox), ADR 0248 packages the Factory Backend as a role-scoped systemd unit (`factory-backend-live.service`, `factory-backend-staging.service`) from a verified Official Release source archive, committed `requirements-host.lock` venv and release-local checksum-verified pinned host CLIs (Node/npm, SOPS, OpenCode, Codex, Claude Code, Vercel, Antigravity and T3) on the unit PATH, binding the Docker bridge `172.24.0.1:8780`/`8781` with one uvicorn worker and no Docker socket. The container-backed `factory-backend:8000` / `factory-staging-backend:8000` stack stays the default until Preview and Production cutover acceptance.
- **Swap Allocation**: Swapfile memory allocation is managed automatically to handle intensive build tasks.

```bash
# Provision a VM Sandbox with Docker support
modal-sandbox --name vm-box --vm
```

Inside the VM Sandbox:

```bash
ssh <printed-instance-alias> "docker --version && docker run hello-world"
```

---

## 3. XFCE Desktop Sandbox (`--xfce`)

When `--xfce` is specified, the launcher automatically provisions an XFCE Desktop Sandbox backed by a VM Sandbox, with a full XFCE 4 graphical desktop, TigerVNC X11 server, noVNC web client, and Google Chrome (see [ADR 0070](../adr/0070-xfce-desktop-and-chrome-in-vm-sandboxes.md)).

Passing `--xfce` automatically enforces VM Sandbox mode (`vm=True`) because graphical desktop environments, IPC message buses (`dbus-x11`), and modern web browsers require full `/dev/shm` shared memory access and burstable RAM up to the VM Sandbox memory limit saved under Host Defaults (16 GiB by default).

### Architecture

```mermaid
graph TD
    Browser["User Web Browser"] -->|"HTTPS / WSS (configured tunnel domain)"| CFTunnel["Cloudflare Tunnel (cloudflared)"]
    subgraph Modal VM Sandbox ["XFCE Desktop Sandbox (--vm --xfce)"]
        CFTunnel -->|"HTTP / WS localhost:3000"| WebSockify["websockify Bridge (port 3000)"]
        WebSockify -->|"TCP localhost:5901"| TigerVNC["TigerVNC Xvnc (Display :1)"]
        TigerVNC -->|"X11 Protocol"| XFCE["XFCE 4 Session (xfwm4, xfce4-panel, dbus-x11)"]
        XFCE -->|"Launch via Menu or Terminal"| Chrome["Google Chrome (--no-sandbox --disable-dev-shm-usage)"]
    end
```

### Components

- **XFCE 4 Desktop**: Complete lightweight desktop suite including `xfwm4` window manager, `xfce4-panel`, desktop application launcher, and `xfce4-terminal`.
- **TigerVNC (`Xvnc`)**: Headless X11 display server listening locally on RFB port `5901` (`Display :1`). Patched Perl wrapper prevents cleanup race conditions when backgrounded.
- **noVNC + websockify**: Serves the browser-based VNC client and bridges WebSocket traffic directly to TigerVNC on port `3000`. Features auto-connection and remote viewport resizing.
- **Google Chrome**: Pre-installed pinned `google-chrome-stable` (`159.0.8154.112-1`, verified against Google's package SHA-256 and size) patched with root container compatibility flags (`--no-sandbox --disable-dev-shm-usage`) for instant launch via CLI or the desktop menu (`Applications -> Internet -> Google Chrome`).
- **Desktop Service Daemon**: Managed via `/usr/local/bin/desktop-service`, providing clean `start`, `stop`, `restart`, and `status` lifecycle control.

```bash
# Provision an XFCE Desktop Sandbox with Google Chrome
modal-sandbox --name desktop-box --xfce
```

For the default desktop port 3000, configure a Cloudflare tunnel token and route before using its hostname. A custom `--xfce-port` also receives a Modal HTTPS endpoint. You can use SSH forwarding when public ingress is unnecessary. See [ingress](ingress.md) for transport details.

## Sandbox lifetime

New Factory launches set a 24-hour maximum lifetime and a 24-hour idle timeout for both Modal runtimes. The idle timeout equals the lifetime because Modal does not count work done through the T3 web UI as activity ([ADR 0133](../adr/0133-sandbox-idle-timeout-equals-lifetime.md)); sandboxes launched earlier keep their 22-hour and 4-hour limits. The Factory Dashboard calculates the lifespan countdown from the sandbox's recorded timeout. A Docker Cloud Sandbox has a fixed 24-hour lifetime instead: Docker deletes it at the deadline, the Dashboard shows the time before launch and while it runs, and there is no renewal. Snapshot retention is separate from the lifetime of a running sandbox. The Sandboxes page lists running sandboxes only. A stopped sandbox keeps its **Sandbox Termination Evidence** for three days in the Factory State Store: a confirmed operator termination, a confirmed lifetime expiry, or **Unknown** with the available exit-code and timing evidence ([ADR 0217](../adr/0217-recoverable-modal-launches-and-sandbox-termination-evidence.md)).

## Python dependency installation

The base image includes Python 3.12. `--modal` enables workspace virtualenv creation, Modal Profile setup, and installation from the target repository's `requirements.txt`; it requires valid `MODAL_TOKENS`. Fresh Dashboard/API Admin Sandbox launches default to Modal SDK and SOPS tooling where supported, regardless of repository or standalone target, unless the operator unchecks **Is this admin sandbox?**; explicit request fields win, the CLI keeps `--modal` and `--sops` off unless passed, and a non-admin launch gets neither default. A Modal launch targeting the Software Factory repository with Modal tooling enabled (the fresh Dashboard/API default for an Admin Sandbox; explicit request fields and the CLI keep `--modal` off unless requested) installs `.[dev,docs]` through that requirements file, including Zensical. Ordinary standalone launches do not automatically create a virtualenv unless a fresh Dashboard/API Admin Sandbox default enables Modal tooling.

Repository dependency installation is declared once in `sandboxes/shared/repo_bootstrap.py` and installed as `repo-bootstrap`. Modal Development Sandbox startup always runs the Node pnpm/npm commands, but runs the Python `.venv`/`requirements.txt` commands only when `ENABLE_MODAL=1`; a selected install failure aborts startup. OpenShell and Docker Cloud sandboxes use `openshell-startup.sh` and do not run `repo-bootstrap`. Host verification requests the same Python command explicitly with `repo-bootstrap --directory /workspace --include python`.

Snapshot restores preserve the existing workspace and virtualenv and skip dependency installation. Install updated requirements manually when restoring an older image. See [snapshots](snapshots.md).
