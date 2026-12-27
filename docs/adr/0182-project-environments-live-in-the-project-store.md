# Project Environments Live in the Project Store

> **Superseded for `env/` by [ADR 0241](0241-core-secrets-stack-and-secrets-store.md)** (2026-12-25): decisions 1, 2, 4 and 5 move repository environments from the Project Store to the Secrets Store. Until the cutover, this ADR still describes the running behavior.

**Status**: Accepted; implemented on 2026-12-10, with the Factory Host candidate amendment on 2026-12-11. Supersedes decision 2 of [ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md), amends principle 1 of `VISION.md` and reconciles the "one home" rule of [ADR 0153](0153-provisioning-has-one-path-and-staging-credentials-have-one-home.md). Builds on [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) and [ADR 0154](0154-staging-credentials-are-encrypted-to-a-key-project-sandboxes-do-not-hold.md). **Amended by**: [ADR 0194](0194-sandbox-access-is-repository-scoped.md) — sandbox access is repository-scoped and raw storage stays private. **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

ADR 0180 moved a Factory Project's manifest, Comparison Reports and Pending Decisions from the Central Config Store into `factory.db`, but left `env/<repo>/default.env`, `staging.env`, `env.map` and mapped files on GitHub. Every dashboard load, launch and environment read still needed GitHub, and the Projects page could not show a project's environment at all. The Project Store is now the durable private state for the rest of the project, so the environments move with it.

## Decisions

1. **All of `env/<repo>/` moves into the Project Store.** `default.env`, `staging.env`, `git.env`, mapped files and `env.map` keep their paths under `env/`, now in the `factory_project_records` table in `factory.db`. `env.map` stays plaintext; every encrypted environment file stays the same age ciphertext.
2. **The keys do not move.** `default.env` keeps the default age key. `staging.env` keeps the Staging Key. The Factory Host holds both; a project sandbox holds only the default key, so the Basic-Auth Project Record API can serve `staging.env` ciphertext that the sandbox cannot decrypt.
3. **One-time import, no mirror.** `ProjectRecordStore.import_from` copies every file under `env/` once, is idempotent, never overwrites a host record that differs, and reports conflicts. After the import, no runtime path reads an environment from GitHub. The old files remain unmodified as history.
4. **Reads and writes go through the Project Store.** `pull-repo-env`, `ghclone`, the sandbox launcher, `deploy-app`, `projects provision`, `projects verify`, `push-repo-env`, the Staging Key migration and the credential-locations report use the Project Store. The CLI uses the local store on a Local Factory and the Basic-Auth `/api/project-records` API elsewhere.
5. **The Projects page decrypts only to display.** `GET /api/projects/{repo}/detail` returns the `default.env` and `staging.env` variable names with one fixed mask. It never returns a value, never reveals a length, and offers no reveal action. A file that cannot be read yields a type-only error and no names. The host's launch, deploy, provision and verify paths keep their existing decryption for their own consumers; none of them returns a value to the browser. Edits remain with the existing commands.
6. **The Projects page shows the environments.** A read-only panel lists both files and their masked variables, so the operator can see what a project carries without GitHub or the command line.

## Considered Options

- **Leave environments on GitHub and only display them on the Projects page.** Cheaper, but the dashboard would still depend on GitHub, and the Project Store would remain an incomplete record.
- **Store decrypted values in `factory.db`.** Rejected: the Project Record API is guarded by the Basic-Auth `WEB_UI_*` credentials every Development Sandbox holds. Plaintext Staging Credentials there would undo ADR 0154. Ciphertext keeps the key boundary.
- **Serve a reveal action on the page.** Rejected for now: the page has no need for a value, and a reveal action would put Staging Credentials in a browser session. A narrower operator surface can be designed later.
- **Keep a mirror on GitHub.** Rejected by the one-owner rule: two copies drift and the dashboard cannot tell which is authoritative.

## Consequences

- `factory.db` backups and `modal-sandbox state backup` now include the project environments. Restoring the host restores them; the old config-store files are the pre-migration archive.
- Deploying this change requires running `POST /api/project-records/import` once on the Factory Host. Until it runs, environment reads return no file rather than falling back to GitHub.
- A sandbox can fetch `staging.env` ciphertext through the Project Record API, but a project sandbox still cannot decrypt it. A factory-repository sandbox holds the Staging Key and can.
- `pull-repo-env` no longer needs a GitHub token to read an environment, though it still needs the repository name and its age key.
- The `projects provision` report, `deploy-app`, `projects verify`, the Staging Key migration and `doctor credential-locations` name the Project Store rather than the Central Config Store.
- `env/<repo>/` remains the path, so the import, export and conflict rules are the same ones ADR 0180 already established.

## Verification

`sandboxes/tests/test_projects/test_record_store.py` covers the `env/` path allowlist, create/compare-and-swap writes, and the idempotent import with conflicts. `sandboxes/tests/test_projects/test_environment_display.py` checks that the detail route returns names and a fixed mask and no value. `sandboxes/tests/test_sandbox/test_env_store.py`, `sandboxes/tests/test_pull_repo_env.py`, the staging tests, `sandboxes/tests/test_push_repo_env`, and `sandboxes/tests/test_host_key` cover the store-backed reads and writes. The dashboard tests cover the read-only environments panel and the detail schema.

## Amendment (2026-12-11): the Factory Host candidate route

The Factory Host card may load a candidate connection from `env/software-factory/` on explicit operator action (ADR 0185 amendment). That route is a separate server-side consumer: it decrypts `default.env` and the mapped `resource_plane_ssh` only to return the allowlisted SSH host, user, port, source, a masked key hint, and key availability. The private key stays server-side. Decision 5 still governs the Projects page, which returns only variable names and fixed masks and no value; this amendment does not add a browser reveal surface.
