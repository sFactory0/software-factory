# Local Factory installer

`install.sh` installs and runs the Docker-based [Local Factory](../docs/adr/0209-installed-local-factory-on-linux.md) on Linux x86_64: the Factory Backend on `127.0.0.1:8000`, the Factory Dashboard on `127.0.0.1:3000`, and SQLite state under the data directory.

## Requirements

- Linux x86_64 with bash 4 or newer.
- Docker Engine and the Compose v2 plugin (`docker compose version`), with a reachable daemon (`docker info`) and `curl`.
- No root: the stack publishes only on loopback, and autostart uses a systemd **user** unit.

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

The installer pulls `${FACTORY_VERSION:-latest}` images, waits up to 180 seconds for `GET /api/health`, then opens `http://127.0.0.1:3000/setup` when a graphical session exists. `--no-open` or `FACTORY_NO_OPEN=1` prints the URL instead. It installs itself at `$FACTORY_APP_DIR/install.sh` and links `software-factory` into `${XDG_BIN_HOME:-$HOME/.local/bin}`. When piped, it saves a copy of the published script (or `FACTORY_INSTALLER_URL`) so later commands keep working.

Install options: `--no-open`, `--skip-pull` (use locally built images without `docker compose pull`), `--start-at-login`, `--dry-run` (writes the environment and Compose files, runs no Docker command and touches no network), `--help`.

## Commands

| Command | Effect |
| --- | --- |
| `software-factory` / `install` | Install and start, generating the login once. |
| `start`, `stop`, `restart` | Lifecycle of the core stack. `stop` keeps data. |
| `status` | Paths, URLs, login, tunnel, autostart, and automation state. |
| `open [--no-open]` | Open (or print) the setup page. |
| `logs [service]` | Follow container logs. |
| `upgrade [--version <tag>]` | Move to `latest` or one published tag, pull, restart, wait for health; restore the previous tag if health fails. |
| `tunnel set\|clear\|status` | Cloudflare Tunnel configuration. |
| `autostart enable\|disable` | systemd user unit, no root. |
| `automations enable\|disable` | Start or remove the optional automation worker. |
| `doctor` | Diagnose platform, Docker, permissions, Compose validity, and health. |
| `compose-config` | Write the Compose file and validate it with `docker compose config --quiet`. |
| `uninstall [--purge --yes]` | Stop and remove the command; `--purge` also deletes app and data. |
| `version`, `help` | Versions and usage. |

## Paths and data

| Path | Contents |
| --- | --- |
| `${FACTORY_APP_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/software-factory}` | `install.sh`, `docker-compose.yml`, `.env` (0600), `automations.enabled`. |
| `${FACTORY_DATA_DIR:-$HOME/.software-factory}` | `login.env` (0600) and `data/factory.db` plus downloaded tools. |
| `login.env` | `WEB_UI_USERNAME=operator` and the generated 24-character password, created once and reused. |
| `.env` | Compose interpolation and container environment; mode 0600. |

The password is printed only by `install` and `status`. `WEB_UI_USERNAME` and `WEB_UI_PASSWORD` in the environment override the saved login for an install without rewriting `login.env`. Directories are created with mode 0700. The compose project is always `software-factory`. A custom `FACTORY_APP_DIR`, `FACTORY_DATA_DIR`, or `XDG_BIN_HOME` must be exported for every later `software-factory` command as well; the launcher resolves them from its environment.

Ports and image tag: `FACTORY_DASHBOARD_PORT` (3000), `FACTORY_BACKEND_PORT` (8000), `FACTORY_VERSION` (`latest`), and optional `FACTORY_BACKEND_IMAGE`, `DASHBOARD_WEB_IMAGE`, `FACTORY_AUTOMATION_WORKER_IMAGE` overrides. A re-run keeps values already in `.env`, so an upgraded tag is not silently reset.

## Tunnel

```sh
software-factory tunnel set --token <cloudflare-tunnel-token> --public-url https://factory.example.com
software-factory tunnel status
software-factory tunnel clear
```

`set` writes `CLOUDFLARE_TUNNEL_TOKEN` and `FACTORY_PUBLIC_URL`, starts the `tunnel` Compose profile, and recreates the backend and dashboard so the public origin takes effect. The public URL must use `https://`. Configure the tunnel's public hostname ingress to `http://factory-backend:8000` (the backend, not the dashboard). `clear` removes both variables, removes the tunnel container, and recreates backend and dashboard.

## Autostart

`software-factory autostart enable` writes `~/.config/systemd/user/software-factory.service` (or under `$XDG_CONFIG_HOME`) with `docker compose up -d`/`down`, reloads units, enables the service, and tries `loginctl enable-linger "$USER"`, warning if that fails. It needs a running systemd user instance (`systemctl --user`); without one it fails and `software-factory start` remains the manual path. `disable` stops and disables the service and removes the unit.

## Automations

`software-factory automations enable` starts the `automations` profile worker, which mounts `$FACTORY_DATA_DIR/data` and `/var/run/docker.sock`. The marker `automations.enabled` in the app directory keeps it enabled across `software-factory start` and `restart`; `disable` removes the container and marker. The systemd unit itself starts only the core stack.

## Upgrade and uninstall

`upgrade` moves to `latest`; `upgrade --version <tag>` selects one published tag. Either records the old `FACTORY_VERSION`, pulls, recreates, and waits for the dashboard health check. If pulling, starting, or health fails, it restores the previous tag in `.env` and recreates the stack (best effort; the failure message names `software-factory logs`).

`uninstall` stops the stack, disables autostart, and removes the `software-factory` link, keeping the app and data directories. `uninstall --purge --yes` also deletes the app and data directories; without `--yes` it refuses.

## Development

Run the installer from a checkout with a temporary app directory so it cannot disturb an installed factory:

```sh
FACTORY_APP_DIR=/tmp/sf-app FACTORY_DATA_DIR=/tmp/sf-data bash installer/install.sh install --dry-run
node --test scripts/installer/installer.test.mjs
```

The tests use temporary HOME/XDG trees and PATH shims; they need no Docker daemon, network, or root, and the `docker compose config` check is skipped when the Compose CLI is absent. `installer/docker-compose.local.yml` is the readable copy of the Compose file embedded in `install.sh`. Change both together: the test compares them byte for byte and validates the checked-in copy with `docker compose config`.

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

The installer defaults to `ghcr.io/youngmahesh/software-factory-factory-backend:latest` and `ghcr.io/youngmahesh/software-factory-dashboard-web:latest`, with the optional automation worker at the same tag. Publish a release in two manual steps:

1. Run the **Container Images** workflow (`.github/workflows/images.yml`) for the full commit and `stack=dashboard`. It builds `sha-<commit>` images for the backend, dashboard, automation worker and the other dashboard-stack services.
2. Run the **Promote Local Factory Images** workflow (`.github/workflows/images-release.yml`) with that commit, an immutable version such as `v0.1.0`, and `latest=true`. It retags the existing digests; it does not rebuild. Keep `require_public=true` for a user-facing release: the workflow fails unless the version tag pulls anonymously, because the installer never asks for a GHCR login.

Run both from the repository that owns the images: `YoungMahesh/software-factory` publishes the `youngmahesh` images, and `sFactory0/software-factory` publishes `sfactory0` images for pre-release testing. The `sfactory0` packages must be made public in GitHub → Packages for an anonymous pull, or the test computer needs `docker login ghcr.io`; set `FACTORY_BACKEND_IMAGE` and `DASHBOARD_WEB_IMAGE` to the `sfactory0` references in that case.

```sh
gh workflow run images.yml --repo YoungMahesh/software-factory \
  -f commit=<full-commit-sha> -f stack=dashboard
gh workflow run images-release.yml --repo YoungMahesh/software-factory \
  -f commit=<full-commit-sha> -f version=v0.1.0 -f latest=true -f require_public=true
```

Deliberately out of scope: macOS and native Windows, deploying a Factory Host, the Resources Dashboard, the Deployment Dashboard, Hosted Apps, the VPS Caddy ingress, the external `dbhost-network`, the T3 host, and the testing worker.
