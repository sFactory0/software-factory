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

The repository ships no sandbox SSH key; there is no repository key or fallback key. On a Factory Host or Local Factory, the backend generates and stores a Factory-managed Ed25519 pair; Factory Settings → Host Defaults shows the public key and fingerprint, and **Rotate SSH key** generates a new pair and displays the private key once. Save that private key at `~/.ssh/modal-sandbox` with permissions `0600` for manual SSH access. Startup generates SSH **server host keys**, not the client key pair. An authenticated Modal client can also connect with `modal shell <sandbox-id>`.

Direct contributor CLI launches do not use the Factory Host key store. They authorize an explicit `SSH_AUTHORIZED_KEY` value when set, otherwise the public key in `~/.ssh/modal-sandbox.pub`, and refuse with guidance when neither exists:

```bash
# Use an unused filename; ssh-keygen prompts before overwriting an existing key.
ssh-keygen -t ed25519 -f ~/.ssh/modal-sandbox
chmod 600 ~/.ssh/modal-sandbox
```

### Deployment runner SSH client key

The Core Factory Stack deployment acceptance checklist ([deploying the Factory](../guides/deployment-backend.md)) runs its Sandbox access item through the Factory Host helper `modal-sandbox sandbox-ssh`, which uses the stored host-managed key, materializes a temporary `0600` file for one SSH command, and deletes it. An Admin Sandbox invokes the helper on the Factory Host through its existing strict host connection and never needs a local `~/.ssh/modal-sandbox`. The deployment preflight checks the Factory Host key state (`managed` passes; `missing` is allowed before a backend generates its initial pair; `legacy` requires the operator to use **Rotate SSH key** in Host Defaults). `FACTORY_HOST_SSH_KEY` is only the connection key for deployment commands to the Factory Host; never derive or reuse it for sandbox access, never copy private key material to a runner, and never edit a launched sandbox's `authorized_keys`. See [ADR 0261](../adr/0261-factory-managed-sandbox-ssh-key.md).

## Configure the Factory

Use the installed [Local Factory](../guides/local-factory.md) and its setup page, or a contributor Local Factory from the section above. In either dashboard, add a Modal Profile under Factory Settings → Modal, add a GitHub Organization Connection under Factory Settings → Connections, review the generated sandbox SSH key under Host Defaults (rotate it when you need a private-key copy), and add Provider Sign-ins under Factory Settings → Providers. The Setup page's checklist explains missing optional Connections.

To deploy a Factory Host instead, use `modal-sandbox onboard` for **Consumer Deployment Mode** from the public Official Release Channel: it needs dashboard login, domain, explicit SSH host/key, DNS credentials, and optional Factory Docs project selection once the Vercel project exists, but no `GH_TOKEN`, `GH_ORG_NAME`, `GHCR_TOKEN`, registry login, or GitHub App for deployment. The Factory Host needs **Docker Engine with Compose v2**, an OpenSSH client, and **Python 3.10 or newer** (`python3`) usable by the SSH user; Python runs the standalone Factory Reservation ledger over strict SSH. For contributor/fork **Source Deployment Mode**, copy `.env.example` to `.env` and also fill the deployment GitHub credentials (`GH_TOKEN`/`GH_ORG_NAME` and optional private-image `GHCR_TOKEN`). Runtime Connections, including the GitHub Organization Connection and Vercel, are configured after the dashboard is reachable.

Direct CLI launches without `--remote` are contributor-only. Their optional variables are documented under [local development](../reference/environment.md#local-development-and-migration-seeds), rather than in the bootstrap template. For sandbox application ingress, without a Cloudflare token, sandbox startup skips its tunnel.

See [environment variables](../reference/environment.md) and [secrets](../architecture/secrets.md) for scope and precedence.
