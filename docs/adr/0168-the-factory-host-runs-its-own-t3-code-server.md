# The Factory Host Runs Its Own T3 Code Server

> **Amended by [ADR 0260](0260-serverless-vercel-control-plane.md) (2026-12-31, issue #1176).**

The serverless Vercel control plane retires the Factory Host T3 Code Server, its `t3-host` Compose service, Host Ingress Proxy route, host pairing links and host T3 backend routes. The historical decisions remain as context; the sandbox T3 Code Server stays unchanged.

**Status**: Accepted (amends decision 3 and the always-on-server rejection of [ADR 0152](0152-t3-code-is-part-of-every-development-sandbox.md); applies [ADR 0114](0114-factory-dashboard-t3-connect.md) and [ADR 0158](0158-operator-decisions-live-in-the-factory-dashboard.md)).

[ADR 0152](0152-t3-code-is-part-of-every-development-sandbox.md) put T3 Code in every Development Sandbox and Automation Run, and deliberately kept an interactive T3 server off the Factory Host. Administering the host still required SSH or the CLI. The operator wants the same T3 experience for the host itself, reached at `t3.<APPS_BASE_DOMAIN>`, with pairing links that are created only when requested.

## Decisions

1. **A persistent T3 Code Server runs on the Factory Host.** It is a Docker Compose service (`t3-host`) deployed at `/opt/t3-host` by `modal-sandbox infra t3-host`, reachable only on the internal `dbhost-network` and published as `https://t3.<APPS_BASE_DOMAIN>` through the existing Host Ingress Proxy. It is not a Development Sandbox and not an Automation Run.
2. **It administers the host, deliberately.** The service runs the same T3 Code release as every sandbox and mounts the operator's home at `/host/root`, `/opt`, and the Docker socket. This reopens ADR 0152's exclusion: the server can read and change host files and control host services. That capability is the point of the service, and the operator accepts the exposure; the process is not offered to project sandboxes and holds no project credentials.
3. **Pairing links are created only on request.** Starting the host service, restarting it, opening the dashboard dialog, and loading a sandbox or host page never mint a Pairing URL. **Generate** in the dashboard mints one single-use link with a 24-hour TTL, and **Copy** copies an existing active link.
4. **One state directory is shared with the Factory Backend.** T3 keeps its persistent state under `/opt/t3-host/state`. The Factory Backend mounts the same directory at `/var/lib/t3-host` and runs the pinned `t3` CLI to list and mint host links, so the Factory Host does not run a second T3 process or expose an extra administrative API.
5. **The dashboard presents the Factory Host as a card below the sandbox list.** Its **T3Code** button opens the same view, generate, and copy flow as a sandbox, without T3 Connect controls. T3 Connect remains a sandbox feature.
6. **Automatic sandbox pairing links are removed.** Sandbox startup, snapshot restore, launcher setup, and sandbox listing no longer create pairing credentials. Existing links remain visible until used or expired. Builder's explicit **Open** action keeps its five-minute handoff token because the user is requesting access at that moment.

## Rejected

- **Reusing a Development Sandbox as the host administrator.** It would be cloud-hosted elsewhere, would not hold host credentials, and would disappear with its sandbox lifetime.
- **Creating a pairing link at host startup or on dialog load.** An access credential that nobody asked for is an unmanaged exposure and makes link history noisy.
- **A second host-only pairing API served by T3.** T3's pairing CLI already writes the authoritative SQLite state; a separate API would duplicate that authority.

## Consequences

- The Factory Host now has an interactive coding-agent surface beside `factory.db`, the Docker socket, and deployment credentials. Its exposure and revocation are the operator's responsibility.
- Deploying the host server is one more `infra` subcommand. The host-image build publishes `software-factory-t3-host` from the same T3 pin as the sandbox and backend images.
- Sandbox launches no longer print a pairing URL or QR code. Operators obtain a link from the dashboard when they need one.
- `T3_HOST_STATE_DIR` defaults to `/opt/t3-host/state`; `T3_HOST_PUBLIC_URL` is derived from `APPS_BASE_DOMAIN`.

## Implementation record

`t3_host_deploy.py` deploys or upgrades the Compose stack and wires the `t3-host` route. `t3_pairing/_host.py` lists and mints host links from the shared state directory. The dashboard adds `HostT3LinksModal` and the Factory Host card; sandbox startup and launcher setup no longer mint credentials.
