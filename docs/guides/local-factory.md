# Local Factory (installed)

A **Local Factory** is the Factory Dashboard and Factory Backend running on your own computer, with saved settings and credentials kept in your data directory. It launches Development Sandboxes on Modal like a Factory Host does, but hosts no Resources Dashboard, Factory Docs, T3 host, or Hosted Apps.

This guide covers the installed distribution for a Linux x64 computer. The other way to run a Local Factory is the contributor checkout: clone the repository, run `pnpm install`, then `pnpm run dev`. Both run the same dashboard and backend; the installed distribution pulls the Factory Host images, while the contributor one runs the code you are editing. See [ADR 0209](../adr/0209-installed-local-factory-on-linux.md) and [ADR 0131](../adr/0131-local-factory.md).

## Installed or contributor

| | Installed Local Factory | Contributor Local Factory |
| :--- | :--- | :--- |
| Use it when | You want the dashboard and sandboxes | You are changing the factory |
| Install | One `curl` command | Clone, then `pnpm install` and `pnpm run dev` |
| Needs | Linux x64, Docker Engine with Compose v2, Python 3.11+ with `venv`, a user systemd session, `curl`, internet | Python 3.11+, Node.js 20+, pnpm 10.31.0, Git |
| Runs | Dashboard image in Compose on `127.0.0.1`; backend as a systemd user unit on the Docker network gateway | `uvicorn` and `next dev` from the checkout |
| Guide | This page | [Local development](https://github.com/YoungMahesh/software-factory/blob/main/readme.md#local-development) |

The installed distribution is the path for someone who just wants to use the dashboard. Neither path needs a root `.env`.

## Prerequisites

- Linux x64 on Ubuntu/Debian, Fedora, or Arch. macOS, native Windows, WSL2, and arm64 are not supported for the installed path.
- Docker Engine with the Compose v2 plugin and a running daemon your user can reach. `docker info` should succeed without `sudo`.
- Python 3.11 or newer with the `venv` module (on Debian and Ubuntu, the `python3-venv` package). The Factory Backend runs from a virtualenv the installer creates from a hash-locked requirements file.
- A user systemd manager (`systemctl --user`). Over SSH, set `XDG_RUNTIME_DIR=/run/user/$(id -u)` first.
- Internet access to fetch the installer and pull the images.

You do not need Node, Git, or a repository checkout. The installer downloads a pinned Node runtime and the pinned provider CLIs into the backend's release, and the backend uses those first.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer refuses any platform other than Linux x64, and a Docker installation it cannot use. It then:

- installs the `software-factory` launcher;
- writes Compose assets to `${XDG_DATA_HOME:-~/.local/share}/software-factory`;
- creates the state directory `~/.software-factory` (mode `0700`) and its generated login;
- writes the Compose environment file at `$FACTORY_APP_DIR/.env` (mode `0600`);
- creates a Python 3.11+ virtualenv for the backend from the hash-locked requirements in the backend image, and installs the `software-factory-backend` systemd user unit;
- downloads the pinned host CLIs (Node and npm, SOPS, OpenCode, Codex, Claude Code, Vercel, Antigravity and T3) into the backend release, checking each download against its pinned digest;
- creates the `software-factory-local` Docker network (172.31.250.0/24) and starts the backend on its gateway, `172.31.250.1`, with the dashboard in Docker on `127.0.0.1`; it waits for both health checks and opens `http://127.0.0.1:3000/setup`.

Set `FACTORY_VERSION` before running the command to install a published tag instead of the default `latest`. The [installer README](https://github.com/YoungMahesh/software-factory/blob/main/installer/README.md) documents its files and operation; the [landing page guide](landing-page.md) describes what the landing page publishes.

## First run

The setup page collects the accounts the dashboard uses:

1. **Modal** — connect a Modal Profile, or paste a token under **Advanced**. Launching a Development Sandbox needs it.
2. **GitHub** — create an organization GitHub App through **Create GitHub App and continue** in **GitHub Organization Connection**, or import existing App credentials under the advanced disclosure. No GitHub token is pasted or stored.
3. **Provider Sign-ins** — add an account for Codex, Claude, Antigravity, or OpenCode under **Providers** and sign it in, so sandboxes and runs can lease it.

These are the same Connections, Providers, and Setup Checklist components a Factory Host uses, and the values live in the local `factory.db` and data directory. They never reach the landing page. Development Sandboxes still run on Modal.

If the browser asks for the dashboard login, `software-factory status` prints it; it is also saved at `$FACTORY_DATA_DIR/login.env` (mode `0600`).

## Lifecycle commands

| Command | Effect |
| :--- | :--- |
| `software-factory start` | Start the stack in the background. |
| `software-factory stop` | Stop the stack; state stays in the data directory. |
| `software-factory restart` | Restart both services. |
| `software-factory status` | Show paths, URLs, the login, and the tunnel and autostart state. |
| `software-factory open` | Open the dashboard setup page, or print its URL. |
| `software-factory logs [backend\|web\|tunnel]` | Follow the backend's systemd journal (`backend`) or the container logs (default). |
| `software-factory upgrade [--version <tag>]` | Move to `latest` or one published tag, restoring the previous tag if the new stack fails its health check. |
| `software-factory tunnel` | Configure, clear, or report the optional Cloudflare Tunnel (`set`, `clear`, `status`). |
| `software-factory autostart` | `enable` installs a systemd user unit for login startup; `disable` removes it. |
| `software-factory doctor` | Diagnose the platform, Docker, permissions, file modes, and health. |
| `software-factory uninstall` | Remove the stack; `--purge --yes` also deletes the app and data directories. |

The dashboard container runs with `restart: unless-stopped`, and the backend is a systemd user unit that the install enables. Closing the browser or the terminal that installed them does not stop either one. They keep running while the computer is awake, Docker is running, and your systemd user session is active; the installer tries to enable lingering so the backend also survives logout.

## Where data lives

| Path | Contents |
| :--- | :--- |
| `${XDG_DATA_HOME:-~/.local/share}/software-factory` | Compose assets and the installed `.env` (mode `0600`) |
| `~/.software-factory` (`FACTORY_DATA_DIR`, mode `0700`) | State root; keep it outside any repository |
| `~/.software-factory/data/factory.db` | Settings, Connections, Provider Sign-ins, and records |
| `~/.software-factory/data/` | Everything the services keep beside the database |
| `~/.software-factory/login.env` | The generated dashboard login |

## Back up and restore

Stop the stack first so SQLite is copied cleanly, copy the whole data directory, then start it again:

```bash
software-factory stop
tar -C "$HOME" -czf local-factory-backup.tgz .software-factory
software-factory start
```

`factory.db` holds your credentials, so treat the archive as secret and keep a copy somewhere other than this computer. With a custom `FACTORY_DATA_DIR`, archive that directory instead. To restore, stop the stack, replace `~/.software-factory` with the copy from the backup, and start it again. An upgrade replaces containers, not the data beside them.

## Upgrade and roll back

```bash
software-factory upgrade --version <tag>
```

`upgrade` moves to `latest`; `upgrade --version <tag>` selects one published tag. It pulls that image tag and restarts the stack; it keeps the previous version and restores it when the new stack fails its health check. A release that changes the database schema opens the existing `factory.db` through the normal migration path, so take a backup before upgrading in case you need to return to older images.

## Optional Cloudflare tunnel

The dashboard and backend are bound to `127.0.0.1`, so nothing outside the computer can call them. A few features need the backend to answer a callback:

- GitHub Organization Connection callbacks for Development Sandboxes and Trusted Device token fetches;
- Trusted Device access through the backend (`FACTORY_PUBLIC_URL`);
- any other feature that reads `FACTORY_PUBLIC_URL`.

Everything else works without a tunnel. To add one, create a named Cloudflare Tunnel, then run:

```bash
software-factory tunnel set --token <cloudflare-tunnel-token> \
  --public-url https://factory.example.com
```

In the Cloudflare tunnel configuration, point the public hostname's service at `http://172.31.250.1:8000`, the backend on the Local Factory's dedicated Docker network. The dashboard stays on loopback; only callback traffic uses the tunnel.

`tunnel set` adds the tunnel sidecar and recreates the backend and dashboard so the backend picks up `FACTORY_PUBLIC_URL`. Run it again after changing the token or URL. `software-factory tunnel clear` removes the sidecar and the public URL.

## Optional autostart

```sh
software-factory autostart enable
```

`autostart enable` installs a systemd **user** unit and enables lingering, so the stack starts when you sign in without root. It is not part of the first-run path.

## Publishing the images

Maintainers release the installed path from a merged `main` commit. Run the **Container Images** workflow for that commit, then the **Promote Local Factory Images** workflow with an immutable version and `latest=true`. Promotion retags the existing `sha-<commit>` digests; it does not rebuild, and its `require_public` gate fails the release unless the version tag pulls without a GHCR login. The [installer README](https://github.com/YoungMahesh/software-factory/blob/main/installer/README.md#release-images) has the exact `gh workflow run` commands, including the development-repository image overrides used for pre-release testing.

## Troubleshooting

| Symptom | Check |
| :--- | :--- |
| The installer stops at Docker | Run `docker info`. A permission error means your user cannot reach the daemon: add the user to the `docker` group, sign in again, and re-run the installer. Start Docker if it is not running. |
| The install stops while it downloads the host CLIs | The pinned CLIs come from their official release hosts. Check internet access and re-run `software-factory install`. A failed download leaves the previous backend release in place and the backend unit stopped. |
| Port 3000 or 8000 is taken | Set `FACTORY_DASHBOARD_PORT` or `FACTORY_BACKEND_PORT` to a free port before installing or starting, then read the new URL from `software-factory status`. |
| The dashboard does not open after install | The first start pulls images and waits for the dashboard health check, which can take minutes. Run `software-factory status`, then `software-factory logs` to see the wait or the failure. |
| A connection or Sign-in fails | Run `software-factory doctor`, then check the same card under Factory Settings in the dashboard. |
| Something broke after an upgrade | `software-factory upgrade --version <previous-tag>` returns to the previous images. |

`software-factory doctor` reports the installation and its prerequisites; `software-factory logs` follows both services. The [installer README](https://github.com/YoungMahesh/software-factory/blob/main/installer/README.md) documents the installer itself.

## Uninstall

```bash
software-factory uninstall
software-factory uninstall --purge --yes
```

`uninstall` removes the stack, the launcher, and any autostart unit, and keeps your data directory. `--purge --yes` also deletes the app and data directories, including `factory.db` and the saved credentials; this cannot be undone, so back up first if you may return.

## Limits

The installed distribution runs the Factory Dashboard and Factory Backend only. It installs no Resources Dashboard, T3 host, Caddy, or Hosted Apps, and it does not deploy a Factory Host; those stay on the Factory Host, which also remains the way to run the factory always-on. macOS, native Windows, WSL2, and arm64 are outside the installed path; the contributor checkout keeps its broader platforms. The installed Local Factory backend runs as the `software-factory-backend` systemd user unit from a locked Python virtualenv, on the gateway of its dedicated Docker network, with the dashboard in Docker ([ADR 0248](../adr/0248-factory-backend-host-service.md) section 7, #880 S3). The Local Factory uses the same pinned host CLIs as the Factory Host's host-service release ([ADR 0248](../adr/0248-factory-backend-host-service.md) S2.5). The [installer README](https://github.com/YoungMahesh/software-factory/blob/main/installer/README.md#known-gaps) lists the remaining gaps, including the backend image reference, which is not pinned by digest.

See [ADR 0209](../adr/0209-installed-local-factory-on-linux.md) and [environment variables](../reference/environment.md#installed-local-factory) for the variables the installer and launcher read.
