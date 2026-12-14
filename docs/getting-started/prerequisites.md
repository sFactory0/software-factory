# Prerequisites and Setup

## Install the Factory on Linux x64

If you want the Factory Dashboard and Development Sandboxes, install the packaged **Local Factory** on a Linux x64 computer (Ubuntu/Debian, Fedora, or Arch). It needs **Docker Engine with Compose v2**, a running daemon your user can reach, and internet; it installs no Node, Python, Git, or `.env`:

```bash
curl -fsSL https://raw.githubusercontent.com/YoungMahesh/software-factory/main/installer/install.sh | bash
```

The installer starts the stack on `127.0.0.1`, waits for the dashboard health check, and opens `http://127.0.0.1:3000/setup`. Connect Modal, a GitHub token, and Provider Sign-ins there; credentials stay on your computer, and Development Sandboxes still run on Modal. Use the [Local Factory guide](../guides/local-factory.md) for lifecycle commands, data, backup, upgrade, the optional tunnel, and troubleshooting. This is the path for someone who just wants to use the dashboard.

The rest of this page is the contributor CLI path. Use it to launch sandboxes directly, change the factory, or run a contributor Local Factory on macOS or WSL2.

## Install the contributor CLI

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

`modal setup` authenticates the launch host. A basic standalone launch does not require `.env` or `MODAL_TOKENS`. The `--modal` option separately enables Modal tooling inside the sandbox and requires valid `MODAL_TOKENS`.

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

## Configure the Factory

For a contributor Local Factory, run `pnpm install` and `pnpm run dev` (no `.env`), or use the installed [Local Factory](../guides/local-factory.md) and its setup page. In either dashboard, add a Modal Profile and runtime GitHub access under Factory Settings → Connections, save your SSH public key under Host Defaults, and add Provider Sign-ins under Factory Settings → Providers. The Builder's Setup Checklist explains missing optional Connections.

To deploy a Factory Host instead, copy `.env.example` to `.env` and fill the Bootstrap Configuration: dashboard login, domain, explicit SSH host/key, deployment GitHub access, DNS and Factory Docs credentials. Runtime Connections are configured after the dashboard is reachable. `GHCR_TOKEN` is optional for public images.

Direct CLI launches without `--remote` are contributor-only. Their optional variables are documented under [local development](../reference/environment.md#local-development-and-migration-seeds), rather than in the bootstrap template. For sandbox application ingress, without a Cloudflare token, sandbox startup skips its tunnel.

See [environment variables](../reference/environment.md) and [secrets](../architecture/secrets.md) for scope and precedence. Node.js and pnpm are needed for `pnpm run dev`, which starts a [contributor Local Factory](https://github.com/YoungMahesh/software-factory#local-development) (Factory Backend and Factory Dashboard, no `.env`), for the [Factory Dashboard](../guides/control-plane.md), [application scaffolding](../guides/applications.md), and [Resource Plane local development](../guides/resource-plane-deployment.md#local-development).
