# Software Factory

Software Factory combines development environments, persistent application resources, and an application starter:

1. **Execution Plane (`sandboxes/`)**: Standard Sandboxes and VM Sandboxes with SSH, T3 Code, Filesystem Snapshots, and optional Cloudflare application ingress, managed by the Factory Backend built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py` running in Docker on the Factory Host).
2. **Factory Dashboard (`dashboard/`)**: A Next.js 16 + React 19 web dashboard and same-origin BFF proxy hosted on Vercel at `https://<APPS_BASE_DOMAIN>` and calling the Factory Host API origin for launching Builder Workspaces, monitoring sandboxes and Modal costs, managing snapshots, editing Scratchpad notes, and jumping to the Resources Dashboard, Deployment Dashboard, and Factory Docs. The Factory Host serves the backend and host API/CLI routes without a host dashboard web fallback.
3. **Deployment Backend (`deployment-backend/`, `sandboxes/sandbox/deployment_host/`)**: Independent Factory Host deployment API and workers with durable SQLite jobs and protected configuration snapshots; see [deployment operations](guides/deployment-backend.md).
4. **Deployment Dashboard (`dashboard-deployer/`)**: Separate browser interface at `https://deploy.<APPS_BASE_DOMAIN>` for Factory Dashboard, Resources Dashboard, and Factory Docs upgrades through Deployment Backend.
5. **Resource Plane (`resource-plane/`)**: The Resources Dashboard (`https://resources.<APPS_BASE_DOMAIN>`) and Resources API for PostgreSQL 16 databases and SeaweedFS S3 buckets. Run it locally with the Node development server and Docker, or deploy the production stack to a VPS.
6. **App Template (`app-template/`)**: A Next.js 16 starter with optional Expo mobile, database, authentication, and agent skills. Materialize it with `create-app`, then optionally provision resources and deploy a Hosted App.

## Choose a workflow

- [Install on your computer](guides/local-factory.md): run one command on Linux x64, connect your own accounts in the browser, and use a Local Factory on that machine while Development Sandboxes run on Modal.
- [Choose a Factory Project workflow](guides/project-workflows.md): start from `projects status`, then select a skill to create, adopt, run, inspect, modify, maintain, or deploy a project and understand where it runs and what happens next.
- [Prerequisites and setup](getting-started/prerequisites.md): install the Factory on Linux x64 or the Modal Sandbox CLI for contributors, and prepare Modal authentication and SSH access.
- [First sandbox](getting-started/quickstart.md): launch a standalone workspace from the Factory Dashboard or the CLI and use its connection details.
- [Application creation and deployment](guides/applications.md): scaffold locally, wire cloud resources, and deploy to wildcard HTTPS.
- [Adopting existing projects](guides/connecting-projects.md): adopt an existing repository, review the Implementation Comparison, integrate approved Factory Features, and verify after merge.
- [Resource Plane deployment](guides/resource-plane-deployment.md): run persistence services locally or deploy them over SSH.
- [Object Storage recovery](guides/storage-recovery.md): retry interrupted provisioning and deletion safely.
- [Factory Backend and dashboard](guides/control-plane.md): deploy the Factory Backend and Next.js dashboard, and use the REST API.
- [Issue verification workspace](guides/issue-workspace.md): open an Issue from the dependency graph, verify it against latest main, clarify findings, and review Close, Update, or Implement actions.
- [Deployment Backend operations](guides/deployment-backend.md): bootstrap, upgrade, back up, and recover the independent deployment controller.
- [Vercel dashboard releases](guides/vercel-dashboards.md): release the two Vercel dashboards and understand which Vercel limits and quotas apply.
- [AI tooling](guides/ai-tooling.md): configure T3 Code providers and Codex, Claude, and Antigravity Sign-ins.

## Shared Agent Skills

The [Factory Project workflow guide](guides/project-workflows.md) maps user goals to the right skill, explains where it runs, and describes its completion handoff. The lifecycle skills are `create-project`, `adopt-project`, `run-app`, `run-project`, `modify-project`, `maintain-project`, and `deploy-project`. `maintain-project` upgrades Factory Features and repairs payload drift against the installed version's contract. Cross-workflow skills include [`current-state`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/current-state/SKILL.md) for capturing a deployed project's website as desktop and mobile screenshots without changing it, [`report-bug`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/report-bug/SKILL.md) for reporting a failed step and its owner, [`agent-feedback`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/agent-feedback/SKILL.md) for filing GitHub issues for factory problems and improvements after a change merges into `main`, and [`create-pr`](https://github.com/YoungMahesh/software-factory/blob/main/sandboxes/shared/skills/create-pr/SKILL.md) for preparing and opening a pull request.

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
