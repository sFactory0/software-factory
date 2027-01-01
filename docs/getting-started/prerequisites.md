# Prerequisites and Setup

## Install the Factory on Linux x64

If you want the Factory Dashboard and Development Sandboxes, install the packaged **Local Factory** on a Linux x64 computer (Ubuntu/Debian, Fedora, or Arch). It needs **Docker Engine with Compose v2**, a running daemon your user can reach, and internet; it installs no Node, Python, Git, or `.env`:

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer starts the stack on `127.0.0.1`, waits for the dashboard health check, and opens `http://127.0.0.1:3000/setup`. Connect Modal, a GitHub Organization Connection (create or import a GitHub App; no GitHub token is needed), and Provider Sign-ins there; credentials stay on your computer, and Development Sandboxes still run on Modal. Use the [Local Factory guide](../guides/local-factory.md) for lifecycle commands, data, backup, upgrade, the optional tunnel, and troubleshooting. This is the path for someone who just wants to use the dashboard.

## Contributor setup

Installed Local Factory users can stop above: they need no Modal Sandbox CLI, no checkout, and no `.env`. Contributors use this group to launch sandboxes directly from a terminal, change the Factory, or run a contributor Local Factory from a checkout. The installer supports only Linux x64, so macOS and WSL2 use this path.

### Install the Modal Sandbox CLI (contributor path)

Use Linux, macOS, or WSL2 with Python 3.11+, Git, and an OpenSSH client. The sandbox base image uses Ubuntu 24.04 with Python 3.12.

```bash
git clone https://github.com/YoungMahesh/software-factory.git
cd software-factory
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
modal setup
modal-sandbox --help
```

`requirements.txt` installs the package with both `dev` and `docs` extras. A minimal runtime installation is `python -m pip install -e .`; test and documentation dependencies are optional for that installation.

`modal setup` authenticates the launch host. A basic standalone launch does not require `.env` or `MODAL_TOKENS`, but every fresh launch reads Shared Agent Skills from the GitHub `config` repository; outside a Factory Host it uses `GH_TOKEN`/`GH_ORG_NAME` from the environment or `.env`, or an authenticated `gh` CLI. The `--modal` option separately enables Modal tooling inside the sandbox and requires valid `MODAL_TOKENS`.

### Run a contributor Local Factory

Run `pnpm install`, then `pnpm run dev` from the checkout. Node.js and pnpm are required. `pnpm run dev` starts a [contributor Local Factory](https://github.com/YoungMahesh/software-factory#local-development) (Factory Backend and Factory Dashboard, no `.env`) for the [Factory Dashboard](../guides/control-plane.md), [application scaffolding](../guides/applications.md), and [Resource Plane local development](../guides/resource-plane-deployment.md#local-development).

## Prepare SSH access

The launcher authorizes the public key read from `sandboxes/shared/ssh-key.pub`. You need its matching private key at `~/.ssh/modal-sandbox`, with permissions `0600`. The repository does not contain that private key.

If you do not have the matching key, create a dedicated pair and replace the launch host's public-key file before launching:

```bash
# Use an unused filename; ssh-keygen prompts before overwriting an existing key.
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
cp ~/.ssh/modal-sandbox.pub sandboxes/shared/ssh-key.pub
chmod 600 ~/.ssh/modal-sandbox
```

For dashboard launches, save your SSH public key under Factory Settings → Host Defaults; the tracked file is only the fallback. Startup generates SSH **server host keys**, not the client key pair. An authenticated Modal client can also connect with `modal shell <sandbox-id>`.

### Deployment runner SSH client key

The Core Factory Stack deployment acceptance checklist ([deploying the Factory](../guides/deployment-backend.md)) runs its Sandbox access item through the launch-response SSH command from the deployment runner: the Factory Host, or an Admin Sandbox when it runs acceptance. Before deployment or launch, that runner must have the operator-owned private key at `~/.ssh/modal-sandbox` with mode `0600`, and its public key must match the configured `ssh_public_key` under Factory Settings → Host Defaults or, when no setting is saved, the tracked `sandboxes/shared/ssh-key.pub` at the pinned commit. `FACTORY_HOST_SSH_KEY` is only the connection key for deployment commands to the Factory Host; never derive or reuse it for sandbox access. The deployment preflight is read-only: when the key is missing, its mode is not `0600`, or it does not match, the run stops and classifies an operator-action credential blocker whose operator step is to place the matching operator-owned private key at `~/.ssh/modal-sandbox` with mode `0600` on the runner and save the matching public key under Host Defaults. Preflight and acceptance never generate, copy, or store private key material and never edit a launched sandbox's `authorized_keys`; the externalized key ownership of ADR 0003 and ADR 0130 decision 8 is unchanged.

## Configure the Factory

Use the installed [Local Factory](../guides/local-factory.md) and its setup page, or a contributor Local Factory from the section above. In either dashboard, add a Modal Profile under Factory Settings → Modal, add a GitHub Organization Connection under Factory Settings → Connections, save your SSH public key under Host Defaults, and add Provider Sign-ins under Factory Settings → Providers. The Setup page's checklist explains missing optional Connections.

To deploy a Factory Host instead, use `modal-sandbox onboard` for **Consumer Deployment Mode** from the public Official Release Channel: it needs dashboard login, domain, explicit SSH host/key, DNS credentials, and optional Factory Docs project selection once the Vercel project exists, but no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`, registry login, or GitHub App for deployment. The Factory Host needs **Docker Engine with Compose v2**, an OpenSSH client, and **Python 3.10 or newer** (`python3`) usable by the SSH user; Python runs the standalone Factory Reservation ledger over strict SSH. For contributor/fork **Source Deployment Mode**, copy `.env.example` to `.env` and also fill the deployment GitHub credentials (`GH_TOKEN`/`GH_ORG_NAME` and optional private-image `GHCR_TOKEN`). Runtime Connections, including the GitHub Organization Connection and Vercel, are configured after the dashboard is reachable.

Direct CLI launches without `--remote` are contributor-only. Their optional variables are documented under [local development](../reference/environment.md#local-development-and-migration-seeds), rather than in the bootstrap template. For sandbox application ingress, without a Cloudflare token, sandbox startup skips its tunnel.

See [environment variables](../reference/environment.md) and [secrets](../architecture/secrets.md) for scope and precedence.
