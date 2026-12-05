# Software Factory

Toolkit for provisioning, managing, and snapshotting isolated cloud execution environments on Modal, paired with stateful persistence infrastructure (PostgreSQL 16, SeaweedFS S3, and control console).

Software Factory is partitioned into cohesive subsystems:
- **`sandboxes/` (Execution Plane)**: Python Modal sandbox engine, CLI (`modal-sandbox`, `create-app`, `create-db`, `create-s3`, `deploy-infra`), Factory Backend built with FastAPI (`sandboxes/sandbox/web.py` and `sandboxes/sandbox/server.py` running in Docker on the Factory Host), test suites, and agent harnesses. Consult the `modal` skill (`.agents/skills/modal/SKILL.md`) when writing or modifying Modal SDK code.
- **`deployment-backend/` (Deployment Backend)**: Independent Factory Host Compose project with private HTTP and separate workers, implemented in `sandboxes/sandbox/deployment_host/`. Owns deployment jobs, SQLite history, and configuration snapshots. For upgrades, backup/restore, or recovery, read [`docs/guides/deployment-backend.md`](docs/guides/deployment-backend.md).
- **`dashboard-deployer/` (Deployment Dashboard)**: Authenticated browser interface and same-origin proxy to Deployment Backend. See [`dashboard-deployer/README.md`](dashboard-deployer/README.md).
- **`dashboard/` (Factory Dashboard)**: Next.js 16 / React 19 web dashboard and same-origin Basic-Auth BFF proxy (`dashboard/apps/web`) deployed to `/opt/sandbox-dashboard` via `modal-sandbox infra dashboard` and backed by the Factory Backend API. See [`dashboard/README.md`](dashboard/README.md). For backend deployment, maintenance, or recovery, read [`docs/guides/deployment-backend.md`](docs/guides/deployment-backend.md).
- **`resource-plane/` (Resource Plane)**: TypeScript/React 19 Next.js 16 console, PostgreSQL 16, SeaweedFS S3, and Model Context Protocol (MCP) server. See [`resource-plane/AGENTS.md`](resource-plane/AGENTS.md) for Resource Plane conventions.
- **`app-template/` (App Template)**: Canonical Next.js 16 + optional Expo React Native starter blueprint materialized by `create-app` (excluded from root `pnpm-workspace.yaml`, with allowlisted skills tracked in `app-template/skills.json`).

## Agent skills

### Issue tracker

GitHub issues on `sFactory0/software-factory` (using `gh` CLI). See [`docs/agents/issue-tracker.md`](docs/agents/issue-tracker.md).

### Triage labels

Canonical five-role triage vocabulary. See [`docs/agents/triage-labels.md`](docs/agents/triage-labels.md).

### Vision

[`VISION.md`](VISION.md) states why the factory exists and the principles new work is checked against. Read it before design work, and when a request seems to pull the factory in a new direction. When you meet a problem that is likely to recur, ask the operator "Should we modify the codebase?" (principle 8). When you stop to ask a question or propose a patch, use the `grill-with-docs` question format (principle 9). Decisions that belong to the operator are taken in the Factory Dashboard, not in a sandbox or at a command line (principle 11); until a dashboard action exists for one, ask in the principle 9 format.

### Domain docs

Single-context layout (`GLOSSARY.md` and `docs/adr/` at repo root). See [`docs/agents/domain.md`](docs/agents/domain.md).

## Delegation

All work on this repository runs in T3 Code threads. Delegated children use the factory delegation default, GPT-6 Luna.

- **Coordinate, delegate the legwork.** Fan independent work out as parallel children (`isolation:"worktree"` when they write). Each brief names its ADRs and its exit criterion. Do a trivial one-step task yourself.
- **Review before merge.** Check each child's result against the code and its ADR. The coordinator owns `VISION.md`, `GLOSSARY.md`, ADR numbers and merges.
- **Children do the work.** A delegated child starts no further children.

## Code & Verification standards

### Testing policy

Before creating, changing, reviewing, or removing tests, changing test configuration, or choosing verification, read and follow [`testing.md`](testing.md). It defines test-value criteria, methods, isolation, performance, and completion requirements for every subsystem.

### Pull request evidence

For every PR, follow the [PR evidence policy](.agents/skills/pr/SKILL.md#pr-evidence-policy): desktop/mobile screenshots for UI changes, Before/After Mermaid flowcharts for code logic changes, explanations for unchanged logic, and explicit notes for missing evidence and known reasons. This applies when creating or updating a PR in any subsystem.

### Verification

- **Automated tests**: Run `pytest` before finalizing changes. All tests and line budgets must pass cleanly.
- **Public repository URL**: Use `https://github.com/YoungMahesh/software-factory` for user-facing links, documentation, GHCR defaults, and anonymous `app-template` release tarballs.
- **Development Repository**: `sFactory0/software-factory` is the private working repository where issues, PRs, and latest changes land first. Set `APP_TEMPLATE_REPOSITORY=sFactory0/software-factory` when testing unreleased package tarballs.
- **Public Repository**: `YoungMahesh/software-factory` is the public mirror for user-facing links, documentation, GHCR defaults, and anonymous `app-template` release tarballs.
- **Root README ([`readme.md`](readme.md))**: Whenever changing CLI commands or flags, environment variables, subsystem structure, repository URLs, or setup/verification steps, update [`readme.md`](readme.md) (and [`docs/guides/cli.md`](docs/guides/cli.md) when CLI options change), re-test any modified commands in `readme.md`, and run `pytest sandboxes/tests/test_documentation_contracts.py sandboxes/tests/test_docs.py` plus `zensical build --strict`.
- **Sandbox live verification**: Target `${GH_ORG_NAME}/software-factory` with `modal-sandbox --testing --repo software-factory` or `sandboxes/scripts/test_live_sandbox.py`. Terminate test sandboxes immediately after verification.

### Universal file line budget and ratchet

- **Limit**: All production code files and executable automated test files (`.py`) in `sandboxes/` must not exceed 500 physical lines (`wc -l`), verified by `sandboxes/tests/test_standards.py`.
- **Exemptions**: Shell scripts (`.sh`), external static fixture data files (e.g. raw JSON fixtures, plain text data files, and environment templates), and `resource-plane/` are exempt.
- **Decomposition pattern**: Decompose large files into directory modules with private internal files behind a single small public interface (`__init__.py`), adhering to deep module principles. Test suites approaching or exceeding 500 lines must be decomposed into modular directory packages or subsystem test modules. Do not create shallow pass-through modules.
