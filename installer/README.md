# Local Factory installer

`install.sh` installs and runs the [Local Factory](../docs/adr/0209-installed-local-factory-on-linux.md) on Linux x86_64. The Factory Dashboard runs in Docker on `127.0.0.1:3000`. The Factory Backend runs as the `software-factory-backend` systemd user unit from a locked Python virtualenv ([ADR 0248](../docs/adr/0248-factory-backend-host-service.md) section 7), bound only to the gateway `172.31.250.1` of its dedicated Docker network `software-factory-local` (172.31.250.0/24). SQLite state lives under the data directory.

## Requirements

- Linux x86_64 with bash 4 or newer.
- Docker Engine and the Compose v2 plugin (`docker compose version`), with a reachable daemon (`docker info`) and `curl`.
- Python 3.11 or newer with the `venv` module (`python3 -m venv`; on Debian and Ubuntu, the `python3-venv` package) for the backend's locked virtualenv.
- Internet access for the first install: the registry images, and the pinned host CLIs from nodejs.org, registry.npmjs.org, github.com and storage.googleapis.com. Node, SOPS and the provider CLIs do not need to be on the host.
- A user systemd manager (`systemctl --user`) for the backend unit. Over SSH, set `XDG_RUNTIME_DIR=/run/user/$(id -u)` first.
- No root: the dashboard publishes only on loopback, and the backend and autostart use systemd **user** units.

macOS, native Windows, WSL2, arm64, and the Factory Host deployment are out of scope for the installed path. The contributor checkout of ADR 0131 keeps its broader platforms.

## Install

From a checkout:

```sh
bash installer/install.sh install
```

Piped, which embeds the Compose file and needs no second download:

```sh
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer pulls the dashboard image and the Factory Backend image for `${FACTORY_VERSION:-latest}`. It takes the backend's source tree and its hash-locked `requirements-host.lock` from that backend image, and creates `backend/releases/<tag>-<image id>` with a `.venv` installed with `pip install --require-hashes`. It then installs the pinned host CLIs (Node and npm, SOPS, OpenCode, Codex, Claude Code, Vercel, Antigravity and T3) into that release's `tools` directory, through the renderer the Factory Host service uses and the pins in `shared/image/manifest.yaml` ([ADR 0248](../docs/adr/0248-factory-backend-host-service.md) S2.5). Every download is checked against its pinned digest, and a failed check stops the install before the backend unit starts. It creates the `software-factory-local` network, starts the backend unit, waits for `GET /health` on the gateway, and then waits up to 180 seconds for `GET /api/health` on the dashboard. It opens `http://127.0.0.1:3000/setup` when a graphical session exists; `--no-open` or `FACTORY_NO_OPEN=1` prints the URL instead. It installs itself at `$FACTORY_APP_DIR/install.sh` and links `software-factory` into `${XDG_BIN_HOME:-$HOME/.local/bin}`. When piped, it saves a copy of the published script (or `FACTORY_INSTALLER_URL`) so later commands keep working.

Install options: `--no-open`, `--skip-pull` (use locally built images without pulling; the backend source comes from the local backend image), `--start-at-login`, `--dry-run` (writes the environment, Compose and backend unit files, runs no Docker command or systemd command and touches no network), `--help`.

## Commands

| Command | Effect |
| --- | --- |
| `software-factory` / `install` | Install and start, generating the login once. |
| `start`, `stop`, `restart` | Lifecycle of the dashboard containers and the backend unit. `stop` keeps data. |
| `status` | Paths, URLs, login, backend unit state, tunnel, and autostart state. |
| `open [--no-open]` | Open (or print) the setup page. |
| `logs [backend\|web\|tunnel]` | Follow the backend journal (`backend`) or the container logs (default). |
| `upgrade [--version <tag>]` | Move to `latest` or one published tag: stage the backend release, pull, restart, wait for health. A failed step switches back to the previous backend release and tag. |
| `tunnel set\|clear\|status` | Cloudflare Tunnel configuration; restarts the backend unit. |
| `autostart enable\|disable` | systemd user unit for the dashboard containers, no root. |
| `doctor` | Diagnose platform, Python, Docker, the backend unit and release, permissions, Compose validity, and health. |
| `compose-config` | Write the Compose file and validate it with `docker compose config --quiet`. |
| `uninstall [--purge --yes]` | Stop and remove the command, the backend unit and the `software-factory-local` network; `--purge` also deletes app and data. |
| `version`, `help` | Versions and usage. |

## Paths and data

| Path | Contents |
| --- | --- |
| `${FACTORY_APP_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/software-factory}` | `install.sh`, `docker-compose.yml`, `software-factory-backend.service` (the rendered unit), `.env` and `backend.env` (both 0600). |
| `$FACTORY_APP_DIR/backend/` | `releases/<tag>-<image id>` (the backend source, its `.venv`, and its `tools` directory of pinned host CLIs), with `current` and `previous` symlinks to the active and retained releases. |
| `${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/software-factory-backend.service` | The installed backend unit. |
| `${FACTORY_DATA_DIR:-$HOME/.software-factory}` | `login.env` (0600) and `data/`, which holds `factory.db` and the files the services keep beside it. |
| `login.env` | `WEB_UI_USERNAME=operator` and the generated 24-character password, created once and reused. |
| `.env` | Compose interpolation and dashboard container environment; mode 0600. |
| `backend.env` | The backend unit's environment: data directory, gateway bind address, Basic Auth login, the public URL, and the `PATH` that puts the active release's pinned CLIs first; mode 0600. systemd applies this file over the unit's own `Environment=` lines, so `PATH` lives here. |

The password is printed only by `install` and `status`. `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` in the environment override the saved login for an install without rewriting `login.env`. Directories are created with mode 0700. The compose project is always `software-factory`. The app and data directories must use letters, digits and `. _ / @ + -` only, because systemd reads the unit file without shell quoting. A custom `FACTORY_APP_DIR`, `FACTORY_DATA_DIR`, or `XDG_BIN_HOME` must be exported for every later `software-factory` command as well; the launcher resolves them from its environment.

Ports and image tag: `FACTORY_DASHBOARD_PORT` (3000, on loopback), `FACTORY_BACKEND_PORT` (8000, on the gateway `172.31.250.1`, never loopback, a wildcard address or the default bridge), `FACTORY_VERSION` (`latest`), and optional `FACTORY_BACKEND_IMAGE` and `DASHBOARD_WEB_IMAGE` overrides. A re-run keeps values already in `.env`, so an upgraded tag is not silently reset.

Basic Auth stays on ([ADR 0131](../docs/adr/0131-local-factory.md) decision 2): the backend refuses routes without the login, and the dashboard reaches it with the same login.

## Tunnel

```sh
software-factory tunnel set --token <cloudflare-tunnel-token> --public-url https://factory.example.com
software-factory tunnel status
software-factory tunnel clear
```

`set` writes `CLOUDFLARE_TUNNEL_TOKEN` and `FACTORY_PUBLIC_URL`, starts the `tunnel` Compose profile, restarts the backend unit so it reads the public URL, and recreates the dashboard. The public URL must use `https://`. Configure the tunnel's public hostname ingress to `http://172.31.250.1:8000`, the backend on the Local Factory's network gateway, not the dashboard. `clear` removes the variables, removes the tunnel container, and restarts the backend and dashboard.

## Autostart

`software-factory autostart enable` writes `~/.config/systemd/user/software-factory.service` (or under `$XDG_CONFIG_HOME`) that runs `docker compose up -d`/`down` for the dashboard, reloads units, enables the service, and tries `loginctl enable-linger "$USER"`, warning if that fails. It needs a running systemd user instance (`systemctl --user`); without one it fails and `software-factory start` remains the manual path. `disable` stops and disables the service and removes the unit.

The backend unit is not controlled by autostart. The install enables it, so it starts at login, and tries `loginctl enable-linger` so it keeps running after a reboot without a login, as the containers did. If lingering cannot be enabled, the install warns and the backend runs only while you are signed in.

## Upgrade and uninstall

`upgrade` moves to `latest`; `upgrade --version <tag>` selects one published tag. It rewrites the installed files for this installer version, pulls the dashboard image, stages the backend release for the new tag beside the current one, restarts the backend unit and recreates the dashboard, and waits for both health checks. The previous release stays as `backend/previous`. If a step fails, it switches back to the previous backend release, restores the previous tag in `.env`, and restarts the stack (best effort; the failure message names `software-factory logs`).

`uninstall` stops the stack and the backend unit, disables autostart, removes the backend unit and the `software-factory-local` network, and removes the `software-factory` link, keeping the app and data directories. `uninstall --purge --yes` also deletes the app and data directories; without `--yes` it refuses.

## Moving a Docker-era install to the host backend

An installation from before the host backend runs the backend as a container that writes root-owned files. To move it:

1. Run `software-factory stop` with the installed launcher.
2. Run `sudo chown -R "$(id -u):$(id -g)" ~/.software-factory/data`, or the `FACTORY_DATA_DIR` you set, to make the state yours. `install` refuses to continue until every file under the state directory is yours.
3. Re-run the installer. It checks the network, stages the backend release with its pinned CLIs, removes the old `factory-backend` container (found by its Compose labels) before the backend unit starts, and then starts the unit. If the container cannot be removed, the install stops and the unit does not start.

An autostart unit from before the move (`software-factory.service`) starts only the dashboard containers, so it can stay enabled. Only one backend ever opens `factory.db`: the container is removed before the unit starts.

## Known gaps

- The backend image is referenced by tag (`latest` by default), not by digest. The repository holds no digest pin for `factory-backend`; each published release records its digest in `official-release.json`, so the backend source is not pinned by digest until a pin is recorded. To pin it yourself, set `FACTORY_BACKEND_IMAGE` to the `ghcr.io/youngmahesh/software-factory-factory-backend@sha256:...` reference from that file; the installer then pulls exactly that image.
- The backend image's `git`, `ssh` and `gpg` are not supplied; the host's own copies are used. The pinned CLIs of the backend release are the ones listed under Install.
- The installer needs Python 3.11 or newer on the host. Ubuntu 22.04 ships Python 3.10, so install a newer Python first.
- Docker's bridge must reach the backend on `172.31.250.1` (the dashboard container calls it through the gateway). A host firewall that blocks traffic from the `br-*` interface to the host will stop the dashboard from reaching the backend.

## Development

Run the installer from a checkout with a temporary app directory so it cannot disturb an installed factory:

```sh
FACTORY_APP_DIR=/tmp/sf-app FACTORY_DATA_DIR=/tmp/sf-data bash installer/install.sh install --dry-run
node --test scripts/installer/installer.test.mjs
```

The tests use temporary HOME/XDG trees and PATH shims for `docker`, `python3`, `systemctl`, `loginctl`, `journalctl` and `curl`; they need no Docker daemon, network, systemd or root. The backend source comes from a fixture tarball. The venv interpreter is a stub that returns a fake pinned-CLI installer, so the downloads are never attempted; the renderer itself is covered by `sandboxes/tests/test_host_service/test_tools.py`. The `docker compose config` checks are skipped when the Compose CLI is absent. `installer/docker-compose.local.yml` is the readable copy of the Compose file embedded in `install.sh`. Change both together: the test compares them byte for byte and validates the checked-in copy with `docker compose config`.

To run the installed stack from images built in this checkout, set the image overrides and skip the registry pull:

```sh
docker build -f sandboxes/Dockerfile --target api -t sf-local-backend:test .
docker build -f dashboard/Dockerfile --target runner -t sf-local-dashboard:test dashboard
FACTORY_VERSION=test \
FACTORY_BACKEND_IMAGE=sf-local-backend:test \
DASHBOARD_WEB_IMAGE=sf-local-dashboard:test \
  bash installer/install.sh install --skip-pull --no-open
```

`--skip-pull` (or `FACTORY_SKIP_PULL=1`) skips only `docker compose pull`; a normal install still pulls the published images.

## Release images

The installer defaults to `ghcr.io/youngmahesh/software-factory-factory-backend:latest` and `ghcr.io/youngmahesh/software-factory-dashboard-web:latest`, Publish a release in two manual steps:

1. Run the **Container Images** workflow (`.github/workflows/images.yml`) for the full commit and `stack=dashboard`. It builds `sha-<commit>` images for the backend, dashboard and the other dashboard-stack services.
2. Run the **Promote Local Factory Images** workflow (`.github/workflows/images-release.yml`) with that commit, an immutable version such as `v0.1.0`, and `latest=true`. It retags the existing digests; it does not rebuild. Keep `require_public=true` for a user-facing release: the workflow fails unless the version tag pulls anonymously, because the installer never asks for a GHCR login.

Run both from the repository that owns the images: `YoungMahesh/software-factory` publishes the `youngmahesh` images, and `sFactory0/software-factory` publishes `sfactory0` images for pre-release testing. The `sfactory0` packages must be made public in GitHub → Packages for an anonymous pull, or the test computer needs `docker login ghcr.io`; set `FACTORY_BACKEND_IMAGE` and `DASHBOARD_WEB_IMAGE` to the `sfactory0` references in that case.

```sh
gh workflow run images.yml --repo YoungMahesh/software-factory \
  -f commit=<full-commit-sha> -f stack=dashboard
gh workflow run images-release.yml --repo YoungMahesh/software-factory \
  -f commit=<full-commit-sha> -f version=v0.1.0 -f latest=true -f require_public=true
```

Deliberately out of scope: macOS and native Windows, deploying a Factory Host, the Resources Dashboard, Hosted Apps, the VPS Caddy ingress, the external `dbhost-network`, and the T3 host. The installer does not run a live install in tests; the systemd unit, the venv and the network are checked offline, and a real install on a Docker host is the operator's check.
