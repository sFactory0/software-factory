# Replace --secret Flag with --repo and Retire Legacy Secret Staging in Sandbox Runner

**Status**: Accepted (Amends [ADR 0013](0013-unified-sandbox-runner.md), [ADR 0028](0028-optional-secret-and-standalone-sandbox-launch.md), and [ADR 0038](0038-centralized-org-credentials-and-in-repo-secrets.md))

## Context
Historically, `sandbox/main.py` used `-s` / `--secret` because each target repository maintained an individual directory on the host under `secrets/<repo>/fetch.env` (ADR 0003). With the acceptance of ADR 0038 (Centralized Organization Credentials and In-Repo Secrets Architecture), all repository authentication consolidated into a single SOPS-encrypted `secrets/github-orgs.env`, and project runtime secrets moved into `.secrets/env.map` inside target repositories. Consequently, the `--secret` argument in `sandbox/main.py` actually designated the GitHub repository being cloned, not a distinct secret file.

Furthermore, testing previously targeted a separate GitHub organization (`software-factory-09-test`). Maintaining separate organizations created credential fragmentation and unnecessary access overhead.

## Decision
1. **Canonical `-r` / `--repo` CLI Flag**:
   - Replace `-s` / `--secret` with `-r` / `--repo` in `sandbox/cli.py` and `sandbox/main.py`.
   - Cleanly remove `-s` and `--secret`.
   - Update all CLI parser error and validation messages to reference `-r/--repo`.
2. **Unified Testing Under the Configured Organization with a `test-` Prefix**:
   - Retire `software-factory-09-test` and `DEFAULT_TEST_ORG`.
   - No organization is hardcoded: resolve the organization from the configured `GH_ORG_NAME` or Host Configuration ([ADR 0130](0130-host-configuration-in-the-factory-dashboard.md)), per [ADR 0054](0054-codebase-de-hardcoding-and-parameterization.md).
   - When `--testing` is provided, automatically ensure the repository name carries the `test-` prefix under the configured organization (e.g. `<org>/test-<repo>`). If the user already provides `test-<repo>`, prevent duplicate prefixing.
   - The current [Test Repository Baseline](../guides/cli.md#command-options) keeps its repository name in testing mode.
3. **Purge Legacy Host Secrets Staging and Startup Fallbacks**:
   - Completely remove legacy `secrets/<repo>/fetch.env` and `secrets_org/` folder resolution from `sandbox/main.py`.
   - Stage `secrets/github-orgs.env` exclusively.
   - Purge legacy `/root/secrets/org/token` and `/root/secrets/repo/fetch.env` fallback branches from `shared/startup.sh`.

## Consequences
- CLI semantics directly describe the action being performed (cloning `--repo`).
- Host repository secret sprawl and legacy fallbacks are eliminated.
- Test workflows use unified organization credentials with predictable, isolated `test-` repository namespaces under the configured organization.

## Amendment (2026-12-13): testing isolation and no in-repo ciphertext

Three rules from retired records survive here:

- **Testing stays isolated by name and by intent, not by a second credential tree.** `--testing` selects only the `test-<repo>` repository under the configured organization, a testing launch never falls back to the production repository, and the test repository reads the same host-held credentials as any other repository.
- **One organization, no separate test organization.** The canonical `software-factory-09-test` organization, `DEFAULT_TEST_ORG` and the `secrets_org/<org>/` credential tree are retired, so there is no test-only token to issue or rotate; `--testing` is the only switch that selects a test repository, and an explicit `owner/repo` still names any repository under the configured organization ([ADR 0054](0054-codebase-de-hardcoding-and-parameterization.md) decision 5).
- **No repository, factory or project, carries credentials or SOPS ciphertext.** `--repo` names a GitHub repository only; its environment files come from the Project Store ([ADR 0182](0182-project-environments-live-in-the-project-store.md)) at launch.
