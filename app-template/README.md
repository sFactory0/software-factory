# App Template

Canonical Next.js 16 web and optional Expo React Native blueprint for Software Factory. It is materialized by `create-app` on a workstation or from `/opt/app-template` inside a sandbox.

The App Template release line begins at `1.0.0` (`VERSION`). A release is published by tagging the committed template tree as `app-template/v<VERSION>`. Published tag content is immutable; breaking generated-project changes require a major version, compatible additions a minor version, and fixes a patch version. Scaffolding records a release only when the selected template tree matches that tag and the generated project's dependency installation, typecheck, production build, and default-branch commit all pass.

```bash
# Full-stack defaults: web, database, authentication, skills, install, and Git.
create-app my-app -y

# Minimal web app without persistence/authentication requirements.
create-app my-demo --no-db --no-auth -y

# Opt-in GitHub + Resource Plane DB + Central Config Store + T3 sandbox.
create-app my-app --cloud -y
```

`apps/web/base` and optional overlays supply the web app. `apps/mobile/base` supplies the mobile client when requested. Shared `packages/theme` and `packages/types` are copied into the generated repository. `skills.json` defines the agent skill allowlist.

This directory is excluded from the factory's pnpm workspace. Run installation, tests, and app commands inside a generated application. Configure `DATABASE_URL` before using database-backed features; credentials and cloud resources are opt-in rather than prerequisites for a minimal web scaffold.

See [application creation and deployment](../docs/guides/applications.md) for local/cloud prerequisites, Hosted App HTTPS, environment handling, and teardown; [CLI reference](../docs/guides/cli.md) for options; and [ADR 0087](../docs/adr/0087-app-template-and-scaffolder-integration.md) for design history.
