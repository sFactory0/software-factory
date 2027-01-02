# Ingress and Connectivity

Sandbox development ingress and VPS production ingress use different transports.

## Sandbox SSH

Startup runs OpenSSH on internal port 2222. Modal exposes an external host and port, which the launcher prints in its connection summary.

The launcher uses the `ssh_public_key` Host Configuration setting ([ADR 0261](../adr/0261-factory-managed-sandbox-ssh-key.md); `sandboxes/sandbox/host_config/_registry.py` and `sandboxes/sandbox/launcher.py`), derived from the Factory-managed key pair generated and stored by the backend. There is no repository key or fallback. **Rotate SSH key** in Factory Settings → Host Defaults generates a new pair and shows the private key once; save it as `~/.ssh/modal-sandbox` for manual SSH. Direct contributor CLI launches authorize `SSH_AUTHORIZED_KEY` or `~/.ssh/modal-sandbox.pub` and refuse when neither exists. See [SSH prerequisites](../getting-started/prerequisites.md#prepare-ssh-access).

A launch named `dev-box` creates an instance such as `dev-box-a1b2c3d4`. The CLI writes the generated instance alias to the launch machine's `~/.ssh/config`, unless `--no-ssh-config` is set. Hosted dashboard launches do not modify the browser user's local SSH configuration.

```ssh-config
Host dev-box-a1b2c3d4
    HostName <printed-modal-host>
    Port <printed-forwarded-port>
    User root
    IdentityFile ~/.ssh/modal-sandbox
    StrictHostKeyChecking no
    UserKnownHostsFile /dev/null
```

Use the actual printed values. You can also use `modal shell <sandbox-id>` with an authenticated Modal client.

## Sandbox application ingress with Cloudflare

Cloudflare support is enabled unless `--no-cloudflare` is passed, but startup requires `CLOUDFLARE_TUNNEL_TOKEN` to initialize the tunnel service. Without a token, startup logs that it is skipping initialization. It does not create a free `trycloudflare.com` quick tunnel.

Configure the tunnel's published application route to reach the sandbox web service on port 3000. `MODAL_SANDBOX_TUNNEL_DOMAIN` supplies the hostname shown in the connection summary; setting it does not create DNS records or configure routing.

The startup port watcher starts `cloudflared` when port 3000 is listening and stops it when that listener disappears. To use an application without public ingress, forward its port over SSH:

```bash
ssh -N -L 3000:127.0.0.1:3000 <printed-instance-alias>
```

## T3 Code, Metro, and desktop endpoints

| Option | Internal port | Transport |
| :--- | :--- | :--- |
| T3 Code (always enabled) | `3775` | Modal HTTPS endpoint with a T3 pairing URL |
| `--react-native` | `8081`, or `--metro-port` | Modal HTTPS endpoint for Metro |
| `--xfce` | `3000`, or `--xfce-port` | noVNC web server; default port uses configured Cloudflare ingress, a custom port also receives a Modal HTTPS endpoint |

The T3 endpoint is present on every new launch and works independently of the Cloudflare application tunnel. Its SSH alias is the sandbox instance name. OpenCode runs as an internal T3 provider; its retired standalone web server and port 4096 are no longer provisioned. A snapshot restore starts T3 only when the saved image contains it; snapshots without T3 are not migrated. See [ADR 0152](../adr/0152-t3-code-is-part-of-every-development-sandbox.md).

`--xfce` implies `--vm`. TigerVNC listens on `localhost:5901`, and noVNC/websockify bridges browser WebSocket traffic to it. Specify `--xfce-password` to enable VNC authentication; the default is passwordless auto-connect. See [runtimes](runtimes.md).

## VPS Host Ingress Proxy

Production Resource Plane and Hosted App HTTPS use Caddy in a separate Docker Compose stack at `/opt/caddy`, connected to `dbhost-network`. This is independent from sandbox Cloudflare tunnels.

- Wildcard ingress (`modal-sandbox infra caddy --wildcard`) routes `https://resources.<APPS_BASE_DOMAIN>` to `resources-web:3000` inside `/opt/caddy/conf/apps/resource-plane.caddy`; standalone non-wildcard hostnames and optional S3 hostnames use site files under `/opt/caddy/conf/sites/`.
- The apex of `APPS_BASE_DOMAIN` (`https://<APPS_BASE_DOMAIN>`) reverse-proxies via `apps-wildcard.caddy` without consuming Modal custom-domain slots: `modal-sandbox infra dashboard` deploys the Factory Backend (`factory-backend:8000`) at `/opt/sandbox-dashboard`, routing the apex CLI/internal paths (`/launch`, `/snapshot`, `/health`, `/api/version`, `/api/sign-ins/sandbox/*`, `/api/t3-usage/*`, `/api/device-access/*`, and `/api/internal/maintenance/*`) directly to `factory-backend:8000` (overridable via `SANDBOX_DASHBOARD_UPSTREAM`), installing the `api.` and Resources Dashboard routes, and returning `404` for apex browser paths. There is no host dashboard web upstream or apex fallback; the apex Factory Dashboard is served from Vercel and `--staging` redirects browser paths to the retained Vercel Preview origin after verification. `modal-sandbox infra caddy --wildcard` configures the same host API/CLI-only apex route. Because Caddy runs in a container, an optional Factory Backend host service binds the `dbhost-network` bridge (`172.24.0.1:8780` live, `172.24.0.1:8781` staging, ADR 0248) and is routed through the same `SANDBOX_DASHBOARD_UPSTREAM` / `FACTORY_STAGING_BACKEND_UPSTREAM` seams; the container-backed upstream remains the default until cutover.
- Hosted Apps use the wildcard certificate for `APPS_BASE_DOMAIN` and snippets under `/opt/caddy/conf/apps/`. The retired Deployment Dashboard and its `deploy.` route were removed (ADR 0247); the first host deployment cleans their route files and rewrites `factory-host-api.caddy` without `/deployment-api` through the validated ingress apply.
- The Cloudflare DNS-01 token for wildcard certificates is stored in `/opt/caddy/.env`, outside Central Config Store (`config/caddy/`) backups.
- The Basic-Auth-protected **Resources Dashboard** (`/ingress`, labeled **Host Ingress Proxy (Caddy)**) mounts `/opt/caddy` on the **Factory Host** to display live container diagnostics, origin-badged routes, structured CRUD for custom routes, and a guarded raw `conf/` editor with `.factory-ingress.lock` coordination, `caddy validate`, automatic rollback, and `caddy reload` (without exposing Host Ingress controls on `/api/mcp` or exposing `/opt/caddy/.env` token values).

See [Resource Plane deployment](../guides/resource-plane-deployment.md) for bootstrap, backup, and restore, and [application deployment](../guides/applications.md) for wildcard DNS and app routes.
