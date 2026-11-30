# Software Factory

Software Factory combines development environments, persistent application resources, and an application starter:

1. **Execution Plane (`sandboxes/`)**: Standard Sandboxes and VM Sandboxes with SSH, T3 Code, Filesystem Snapshots, and optional Cloudflare application ingress, managed by the Factory Backend built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py` running in Docker on the Factory Host).
2. **Factory Dashboard (`dashboard/`)**: A Next.js 16 + React 19 web dashboard and same-origin BFF proxy deployed to `/opt/sandbox-dashboard` and exposed at `https://<APPS_BASE_DOMAIN>` for launching Builder Workspaces, monitoring sandboxes and Modal costs, managing snapshots, editing Scratchpad notes, and jumping to the Resources Dashboard, Deployment Dashboard, and Factory Docs.
3. **Deployment Backend (`deployment-backend/`, `sandboxes/sandbox/deployment_host/`)**: Independent Factory Host deployment API and workers with durable SQLite jobs and protected configuration snapshots; see [deployment operations](guides/deployment-backend.md).
4. **Deployment Dashboard (`dashboard-deployer/`)**: Separate browser interface at `https://deploy.<APPS_BASE_DOMAIN>` for Factory Dashboard, Resources Dashboard, and Factory Docs upgrades through Deployment Backend.
5. **Resource Plane (`resource-plane/`)**: The Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`) and Resources API for PostgreSQL 16 databases and SeaweedFS S3 buckets. Run it locally with the Node development server and Docker, or deploy the production stack to a VPS.
6. **App Template (`app-template/`)**: A Next.js 16 starter with optional Expo mobile, database, authentication, and agent skills. Materialize it with `create-app`, then optionally provision resources and deploy a Hosted App.

## Choose a workflow

- [Prerequisites and setup](getting-started/prerequisites.md): install the CLI and prepare Modal authentication and SSH access.
- [First sandbox](getting-started/quickstart.md): launch a standalone workspace and use its printed connection details.
- [Application creation and deployment](guides/applications.md): scaffold locally, wire cloud resources, and deploy to wildcard HTTPS.
- [Resource Plane deployment](guides/resource-plane-deployment.md): run persistence services locally or deploy them over SSH.
- [Object Storage recovery](guides/storage-recovery.md): retry interrupted provisioning and deletion safely.
- [Factory Backend and dashboard](guides/control-plane.md): deploy the Factory Backend and Next.js dashboard, and use the REST API.
- [Deployment Backend operations](guides/deployment-backend.md): bootstrap, upgrade, back up, and recover the independent deployment controller.
- [AI tooling](guides/ai-tooling.md): configure T3 Code providers and Codex, Claude, and Antigravity Profiles.

## Reference

- [Domain glossary](reference/glossary.md)
- [CLI commands and options](guides/cli.md)
- [Environment variables and precedence](reference/environment.md)
- [Architecture overview](architecture/overview.md)
- [Ingress and connectivity](architecture/ingress.md)
- [Filesystem snapshots and persistence](architecture/snapshots.md)
- [Secrets and credential lifecycle](architecture/secrets.md)
- [Documentation build and deployment](guides/deploying-documentation.md)
- [Architecture decision history](adr/index.md)

The guides describe current behavior. ADRs record decisions at the time they were made; later decisions may amend or supersede them.
