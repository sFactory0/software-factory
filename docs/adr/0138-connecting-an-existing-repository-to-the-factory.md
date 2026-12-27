# Connecting an Existing Repository to the Factory

**Status**: Accepted and implemented. Step 5 no longer runs the project's own tests from 2026-12-09; see the Amendment at the end. Extends the inventory work that left capability integrations as later work, and builds on [ADR 0135](0135-app-template-as-separately-versioned-factory-features.md), [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md) and [ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md). The flow gains a Comparison step ([ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md)). **Amended by**: [ADR 0181](0181-project-adoption-and-project-absorption-replace-connection-and-absorption.md) — the flow is one Project Adoption Workflow and the skill is `adopt-project`. **Superseded by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — Project Adoption, Implementation Comparison, Project Absorption and Factory Feature ownership are removed; existing rows remain untouched.

Bringing an existing repository onto the factory's services is a sequence of separate steps run by `modal-sandbox projects`, not a single action. Project Connection stays exactly what it was defined as: registration, with no change to application code. Everything after it integrates Factory Features, and each feature is recorded only after it verifies.

## Layers

1. **The CLI is authoritative.** `modal-sandbox projects` gains `detect`, `provision`, `sync` and `verify` beside `connect` and `retry`. Detecting need, provisioning, syncing payload files, verifying and writing the manifest never depend on an agent's judgment.
2. **A Shared Agent Skill, `connect-project`,** in `sandboxes/shared/skills/` sequences those commands and does the judgment work: installing packages, writing glue files, and replacing the project's own implementation of a service. It is not distributed to connected projects.
3. **A guide in the documentation** gives operators without agents the same path.

## The flow

1. `connect <repo>` registers the repository.
2. `detect <repo>` is read-only. It lists the services the code needs, the features already adopted, and any entries that are stale or behind. A service is evidenced when a recognized client library is declared and imported by non-test source. Placeholder variables, compose services and unused dependencies do not count, and an unrecognized library is reported for the operator to classify. `styling`, `mobile` and `agent-skills` cannot be detected, so the operator chooses them. The operator confirms the list.
3. `provision <repo> <feature>...` creates the Resource Plane resources in a Resource Plane Project named after the repository and writes the Staging Credentials to `staging.env`. It creates empty resources and moves no existing data; moving data is the operator's job, described in the guide with explicitly pulled credentials.
4. The skill works on a branch: it installs the packages, runs `sync` for the payload files, writes the glue files, replaces the project's implementation, runs the project's checks, and opens a pull request.
5. After the operator merges, `verify <repo> <feature>...` checks the merged default-branch commit. It runs the common gate (install, typecheck, production build and the project's own tests), confirms the payload files match their package versions, deploys to the Staging Environment, and reads the health route's `checks`. Only then does it record `version` and `verified_commit`. A failed manifest write keeps the existing retry receipt ([ADR 0180](0180-factory-project-records-live-in-the-host-project-store.md)).

Nothing is recorded from a branch.

[ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md) inserts a **Comparison** between steps 2 and 3, so the flow is: connect, detect, Comparison, operator confirmation, provision, replace code, verify. The Comparison compares the project's own implementation of what the factory owns with the factory's, before anything is replaced, and may lead the operator to keep the project's own or to approve an Absorption Proposal. The step numbers above are unchanged.

## Where `verify` runs

`verify` runs `deploy-app`, which needs the Factory Host's SSH access, and reads `staging.env` itself. It therefore runs only from the Factory Host or from a factory-repository Development Sandbox through the Factory Host ([ADR 0220](0220-live-verification-runs-from-factory-repository-sandboxes-through-the-factory-host.md)), and never inside the project's sandbox. The skill ends by handing the operator the exact command.

## Re-runs

A re-run compares code evidence, the manifest and the default branch. It adds what is missing after confirmation, reports stale or behind entries, and never removes or upgrades one by itself. A feature the operator declined is not remembered and is asked about again.

## Access to the Staging Environment

The hostname is public. For a project with the `auth` feature, sign-up is restricted to an allowlist of emails that is closed when empty, and the flow asks the operator for the emails to put in `staging.env`. A project without authentication is fully public, and the flow says so and asks before deploying.

## Considered Options

- **Record from the working branch in one sitting.** Rejected: the manifest records only commits on the default branch.
- **An agent-only skill with no CLI.** Rejected: an agent's say-so cannot be the record of what a project has received.
- **Declare the needed features inside the repository.** Rejected: a project repository carries only what the project needs (principle 4 of `VISION.md`).

## Amendment (2026-12-09): `verify` no longer runs the project's own tests

Step 5 ran "install, typecheck, production build and the project's own tests". The operator removed the tests from the gate. The Development Sandbox that wrote the code already runs them, and the gate gives project commands no database and no credential on purpose, so a project whose tests use a database failed there by construction, which blocked the deploy and the record.

- The gate is install, typecheck and production build. `--acknowledge-test-failures` goes with the tests.
- A recorded `verified_commit` now means: the commit installs from its lockfile, type-checks, builds, deploys to the Staging Environment, and answers a health route that shows its resources working. It does not mean the factory re-ran the project's tests. Principle 3 of `VISION.md` still holds: the factory's own tool writes the record, for work that tool checked.

The code (`sandboxes/sandbox/projects/_gate.py`, `_verify.py` and `_verify_cli.py`) and the documents that describe the gate (`docs/guides/cli.md`, `docs/guides/connecting-projects.md` and `readme.md`) are complete.
