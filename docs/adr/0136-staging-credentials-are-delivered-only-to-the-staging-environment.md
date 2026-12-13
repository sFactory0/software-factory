# Staging Credentials Are Delivered Only to the Staging Environment

**Status**: Accepted and implemented (completed by [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md) and [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md); tracking issue #296, rolled out 2026-12-05). Extends [ADR 0093](0093-central-config-store-and-dashboard-scratchpad.md) and the repository environment decisions now recorded by [ADR 0065](0065-retire-in-repo-env-map-and-standardize-ghclone-on-env-store.md). **Amended by**: [ADR 0182](0182-project-environments-live-in-the-project-store.md) — the environments now live in the Project Store; the delivery rule is unchanged.

A Factory Project's Resource Plane credentials, such as its database URL and object-storage keys, are Staging Credentials. They live in a staging-only file in the project's folder in the Central Config Store, named `staging.env`. `deploy-app` reads it on top of the project's default environment. Sandbox launches, environment-map delivery and repository clone helpers do not deliver it. An operator can still pull it explicitly by name. Local Environment values are not secret and are never stored in the Central Config Store.

## Context

Today every environment file in a repository's config-store folder is merged into both the deploy environment and the sandbox environment. A staging file would therefore reach Development Sandboxes, and a sandbox running the app's development server could connect to the staging database. The Staging Environment is the project's only hosted environment, so that database may hold real data.

## Considered Options

- **Keep one merged environment and trust operators to avoid staging in sandboxes.** Rejected: one `pnpm dev` in the wrong place is enough, and agents work in sandboxes unattended.
- **Deliver the staging file to sandboxes under different variable names.** Rejected: the credentials are still present and usable in the sandbox.

## Consequences

- The connect flow writes provisioned credentials straight to `staging.env` and never to a local `.env`.
- A sandbox can build and test a project, but it cannot reach the staging database unless an operator pulls the credentials on purpose.
- The explicit pull must be able to select the staging file by name, which may need a new option on the pull command.
