# Provisioning Has One Path and Staging Credentials Have One Home

**Status**: Accepted and implemented, with the `projects verify` refusal of decision 7 relaxed for factory-repository sandboxes from 2026-12-09 (tracking issue #296). Completes [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md). Amends [ADR 0078](0078-create-db-cli-for-db-host-postgres-connections.md) and [ADR 0079](0079-create-s3-cli-for-db-host-s3-object-storage.md) (their `--write-env` and `--push-vault` options), [ADR 0087](0087-app-template-and-scaffolder-integration.md) (`create-app` provisioning and vault push) and [ADR 0089](0089-prompt-homepage-and-t3-launch-coordinator.md) (the Builder's automatic database). Narrows the sandbox access of [ADR 0081](0081-monorepo-architecture-for-execution-and-resource-planes.md). Applies [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) (principle 12 of `VISION.md`) and realizes principles 2, 6 and 11. **Amended by**: [ADR 0182](0182-project-environments-live-in-the-project-store.md) — `staging.env`'s one home is now the Project Store. **Amended by**: [ADR 0239](0239-retire-builder-and-model-fallback-from-the-core-factory-stack.md) — the Builder's scratch-app database is retired with the Builder; Provisioning stays the one path for retained Projects.

**Amended by**: [ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md) (the operator machine is replaced by the Factory Host and factory-repository sandboxes through it).

A Factory Project's Resource Plane credentials are written to one place, `staging.env` in the Central Config Store, by one operation: **Provisioning**, the function behind `projects provision`. No other path creates a database or bucket and records its credentials. The Builder stops creating a database for scratch apps, `create-app` calls Provisioning instead of writing the credentials itself, `create-db` and `create-s3` write no file, and `push-repo-env` refuses to push a Resource Plane credential anywhere but `staging.env`. The Resource Plane admin token is delivered only to sandboxes launched for the factory's own repository.

## Context

[ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) decided that Staging Credentials never reach a Development Sandbox and that the connect flow writes them straight to `staging.env`. `projects provision` does exactly that, and `deploy-app` and the sandbox delivery code already honor it. But the older paths were never moved, so four of them still contradict it:

- The Builder creates a Resource Plane database for every scratch Next.js app, with no operator approval, and writes its `DATABASE_URL` into the sandbox `.env` and `.git/env-vault/default.env`.
- `create-app --provision-db`, `--provision-s3` and `--cloud` write the credentials into the generated `.env`, replacing the app's working local database URL with the staging one, and `--push-vault` then pushes that `.env` to `default.env`, which every sandbox and deploy for the repository receives.
- `create-db` and `create-s3` write the same values to `.env` with `--write-env`, and push them with `--push-vault`.
- `push-repo-env` copies any key of a root `.env` into `default.env`, with no filter.

Each one breaks principle 2 (a resource nobody confirmed), principle 6 (a local run that quietly talks to the Staging Environment, which may hold real data, instead of the Local Environment) or both. The key names are also repeated in `_provision.py` and `s3_host.py` and nowhere declared. And every sandbox receives the Resource Plane admin token, whose API can return any project's database credentials, so a sandbox could provision, or read a Staging Credential, without the operator.

## Decisions

1. **Provisioning is the only path that records Resource Plane credentials, and `staging.env` is their only home.** No other code writes a Staging Credential to a local `.env`, a sandbox vault or `default.env`.
2. **A Scratch Workspace starts without a database.** The Builder no longer provisions one. A repository-less app shows no need for a resource (principle 2) and has no repository name, so no `staging.env` location exists. A VM Sandbox gives it a Local Environment (Docker and Postgres); a Standard Sandbox cannot run Docker, so the starter boots and `/api/health` reports `degraded`. When the app becomes a Factory Project it gets resources through Provisioning. `database_name` stays on existing records.
3. **`create-app` keeps its provisioning flags as the operator's typed approval and calls Provisioning.** `.env` keeps only Local Environment values. `--push-vault` is removed, and `--cloud` stops implying it, because nothing a scaffold writes belongs in `default.env` (ADR 0136: local values never enter the Central Config Store). The principle 11 follow-up is implemented on `/projects` (`dashboard/apps/web/components/projects/project-detection-panel.tsx`, `sandboxes/sandbox/projects/_routes.py`, `sandboxes/sandbox/projects/_adoption.py`; [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md) and [ADR 0226](0226-retire-decisions-from-the-core-factory-stack.md)).
4. **`create-db` and `create-s3` write no file.** `--write-env`, `--env-var` and `--push-vault` are removed outright. They print the connection details; project-scoped use goes through Provisioning.
5. **The Staging Credential keys are declared once, and `push-repo-env` checks values, not names.** A table names the keys a provisioned resource writes. `push-repo-env` refuses a declared key whose value points at the Resource Plane host or S3 endpoint, or a `DATABASE_URL` that carries the `sslrootcert=ca.crt` marker every Resource Plane-issued URL ends with (because the issued host is `PUBLIC_POSTGRES_HOST`, which can differ from the API domain), when the destination is not `staging.env`, so an external database URL without the marker still passes. A source test fails when non-test code writes a declared key to a local `.env` or a vault `default.env`.
6. **Existing state is left in place and reported.** Databases already created for scratch apps and `default.env` files already pushed may hold real data, so nothing migrates or deletes them. A read-only `doctor` report lists repository, file and key names and Builder database names, never values; the operator moves or drops them.
7. **The Resource Plane admin token reaches only sandboxes launched for the factory repository.** The registry declares the delivery scope as data; the launcher honors it on every launch path. A project, scratch or standalone sandbox has no admin token, so Provisioning fails there for want of the credential. That is a boundary, where a refusal keyed on `SANDBOX_NAME` would be a speed bump that also gets in the way of the operator, who develops the factory from its own sandboxes and already holds every operator credential there. `projects verify` and `compare decide|file` keep their existing refusal. Running sandboxes and snapshots keep their environment.

## Considered Options

- **Keep the Builder's database behind a launch-form toggle.** Rejected: a repository-less app still has nowhere to put the credentials that ADR 0136 allows.
- **Remove provisioning from `create-app`.** The stricter reading of principle 2, but it breaks the one-command `create-app --cloud` flow of [ADR 0087](0087-app-template-and-scaffolder-integration.md) before the dashboard approval exists. Calling the one shared function keeps the flow and removes the second code path.
- **Retarget `--write-env` to `staging.env`.** Rejected: `create-db` and `create-s3` are not project-scoped, and the result would duplicate `projects provision`.
- **Refuse provisioning commands inside any sandbox.** Rejected for decision 7's reason; it protects nothing once a sandbox holds the token, since the Resource Plane API is reachable by `curl`.
- **Block credential keys by name in `push-repo-env`.** Rejected: it would also refuse an external `DATABASE_URL`.

## Consequences

- A scratch app that wants a Resource Plane database must become a Factory Project first; the Builder no longer saves that step.
- `provision`, `create-db`, `create-s3` and `create-app --cloud` work in sandboxes launched for the factory repository and on the Factory Host, and fail with a missing-token error in other sandboxes.
- Not covered here: every sandbox still receives the GitHub token and the age key, which together can decrypt `staging.env` from the config repository by hand. [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md) closes that gap with a second age key for `staging.env` that project sandboxes do not hold (issue #302).
- Operators with scratch apps or pushed `default.env` entries from before this change see them in the `doctor` report and decide what to do.

## Amendment (2026-12-09): `projects verify` may run in a factory-repository sandbox

Decision 7 kept the refusal of `projects verify` in every sandbox, while [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md) lists the sandboxes launched for the factory repository among the places where `projects verify` keeps working. The code followed decision 7 and refused both. The operator settled it in favour of ADR 0154: `verify` may run on the Factory Host, or from a factory-repository Development Sandbox through the Factory Host ([ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)), and it refuses every other sandbox.

- The launcher marks a factory-repository sandbox with `FACTORY_REPOSITORY_SANDBOX=1`. The mark is derived from the same declared `factory-repository` launch scope that decides delivery of the Staging Key and the Resource Plane admin token (`launch_scope_allows`), so no second list of repositories exists (principle 12 of `VISION.md`).
- The mark is a convenience, not a boundary. A project sandbox holds no SSH key to the Factory Host and no Staging Key, so `verify` could not deploy there even if the variable were set by hand. The boundary is the absent credentials, as decision 7 says.
- A running sandbox and a snapshot keep the environment they were launched with, so a factory-repository sandbox launched before this change must be relaunched to carry the mark.
- `compare decide|file` keep their refusal in every sandbox.
- The credentials map now lists factory-repository sandboxes as holders of the Factory Host SSH settings and the pinned host key, which is what this ADR and ADR 0154 already assume of those sandboxes.

## Amendment (2026-12-09): the `--cloud` shorthand is removed

Decision 3's `create-app --cloud` shorthand is removed. `create-app` still calls Provisioning through the explicit `--provision-db` and `--provision-s3` flags, and `--deploy` requires `--github`. The provisioning boundary is unchanged: Staging Credentials are written only to `staging.env`. New auth provisioning writes `SIGNUP_OPEN=true` by default under [ADR 0178](0178-staging-sign-up-is-open-by-default.md); an existing setting is preserved until `--signup-open` or `--no-signup-open` changes it, and `--no-signup-open` restores allowlist-only sign-up.
