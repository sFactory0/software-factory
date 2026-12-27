# A Factory Project Carries a Portable Core and Runs Without the Factory

**Status**: Accepted design; implementation pending. Decision 5 (the Clean-Room Run) has been frozen since 2026-12-09 to make deployment faster; see the Amendment at the end. Amends [ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md) (the payload files) and [ADR 0139](0139-service-contracts-health-database-and-object-storage.md) (the hosting contract), builds on [ADR 0141](0141-factory-packages-are-distributed-as-release-tarballs.md) and [ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md), and realizes principle 10 of `VISION.md`. **Amended by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — App Template source is project-owned, removed adoption/feature/Vercel-hosting behavior is superseded, and repository environment records remain.

The operator wants the factory to control how every project is built, tested and hosted, everything except the product's logic, and also wants every project to run without the factory, because the factory is open source and its projects should be open-sourceable. These pull in opposite directions only if control means hiding files. Today the committed hosting `docker-compose.yml` works only on the Factory Host (it joins the external network `dbhost-network` and mounts `.certs`), the factory's files can silently replace a project's own files of the same name, and `verify` proves only that the project works in Staging.

## Decisions

1. **Control by generating and checking.** Everything needed to build, test and run the project anywhere is committed to it, in standard formats and under conventional file names: the **Portable Core**. That is `Dockerfile`, `.dockerignore`, a `docker-compose.yml` that runs on any Docker host, `.env.example` and the run steps in the README, and the lockfile. Each factory-written file starts with a "Factory-owned" header. `sync` writes them and `verify` checks that they match the installed package version, so a hand edit is flagged and an improvement reaches every project by upgrade (principle 5).
2. **The Host Overlay is the factory's own.** What only the Factory Host needs (joining `dbhost-network`, mounting the Resource Plane CA certificate and setting its path, container naming, routing) is a compose overlay that `deploy-app` writes beside the project's files at deploy time and passes with `-f` to every compose command it runs. It is never committed to the project and holds no secret. The Portable Core reads every per-project value from environment variables only.
3. **The factory's packages stay the only runtime dependence.** They are public, anonymous release tarballs pinned by the lockfile's integrity hash (ADR 0141), plus the Portable Core above. A project needs no factory credential, tool or service to clone, install, build, test or run.
4. **Existing files are never overwritten silently.** The Portable Core uses the conventional names. A project's own file of the same name is dealt with once, at Adoption, when the Comparison (ADR 0142) looks at it; from then on the file is factory-owned. `projects sync` never replaces an existing file that differs from the factory's and does not start with the Factory-owned header: it stops, names the file, and continues only when given `--overwrite`. Files that earlier payload versions shipped without a header are recognized by the digests of those versions, so a project the factory already synced is not blocked. Files whose names tools fix (`pnpm-workspace.yaml`, `apps/web/drizzle.config.ts`) follow the same rule.
5. **A Clean-Room Run proves independence.** `verify` runs the project from a fresh checkout of its default branch with no factory credential in the environment, a throwaway PostgreSQL, and only the Portable Core: it builds the image, applies the migrations, starts the app and requires `/api/health` to report `ok`. A project that fails is not recorded as verified. Docker is required where `verify` runs, and there is no skip.

## Considered and rejected

- **Docker as a Factory Feature of its own.** A feature is chosen by what the project's code uses (principle 2) and has a package that `sync` and `verify` read; Docker is needed by every hosted project, has no code to package, cannot be detected from code, and its compose `migrate` service depends on the `web` contract (ADR 0139). The only gain, releasing a Dockerfile fix without a `web` release, is small.
- **Factory-only file names** (`Dockerfile.factory`, `docker-compose.factory.yml`). They remove name collisions, but a stranger no longer finds the files where tools and people look, and the collision is already handled at Adoption.
- **Supplying the hosting files at build time instead of committing them** (the closed-platform model). The repository would be smaller and improvements would reach projects on the next deploy, but a clone could not be built or hosted without the factory, which breaks principle 6.

## Consequences

- The `web` payload's `docker-compose.yml` is split into the portable file and the overlay, so `web` gets a new Feature Version. A project on the earlier compose keeps deploying, because the overlay repeats names that Compose merges.
- `deploy-app` passes the overlay to the build, the `migrate` run, the start and the log commands, and the host-ingress runtime-file checks include it.
- `verify` needs Docker where it runs. It already needs the project's build to pass; the Clean-Room Run adds a second build and a throwaway database.
- The packages' public home must stay public and anonymous. Mirroring them to a registry later (ADR 0141, decision 7) lowers that risk and changes only dependency lines.
- The two payload files that shipped without a header (`.dockerignore`, `pnpm-workspace.yaml`) gain one, which is part of the same release.

## Amendment (2026-12-09): the Clean-Room Run is frozen

The operator froze decision 5 so that deploying a Factory Project is as fast as possible. While it is frozen, `verify` does not run the Clean-Room Run. The step's code (`sandboxes/sandbox/projects/_clean_room*.py`) and its tests stay as they are, so it can be switched on again; nothing new is built on it meanwhile.

**Why.** In the first deployment of a new Factory Project, `verify` built the same commit three times on the Factory Host: the gate's production build, the Clean-Room Run's image build with a throwaway database, and the deploy's image build. The Clean-Room Run adds an image build and a database start to every `verify`, while the health check of the deployed Staging Environment already shows that the app starts and reaches its database.

**What stays.** Decisions 1 to 4 are unchanged: the Portable Core is still committed, synced and checked against its package version, the Host Overlay is still added at deploy time, and `sync` still never overwrites a project's own file silently.

**What is given up while frozen.**
- `verify` no longer proves that a project runs from its committed files alone, with no factory credential and a throwaway database. Principle 6 of `VISION.md` names that run as its proof, and principle 10 relies on it. `VISION.md` is not edited here: its wording is the operator's to decide, and until then the Portable Core check above is the only enforcement.
- `verify` no longer needs Docker where it runs: the Docker preflight left with the step.

**Implementation.** `verify` reports the step as `skipped` with the detail `frozen (ADR 0144 amendment)`, runs no Docker command and has no Docker preflight. `projects/_clean_room.py`, `projects/_clean_room_env.py` and their tests are unchanged. `docs/guides/cli.md`, `docs/guides/connecting-projects.md` and the Clean-Room Run entry of `GLOSSARY.md` describe the frozen state.

**Tests (2026-12-14).** The sandbox check (`pnpm check`, [ADR 0187](0187-developer-checks-and-prepared-test-run-builds.md)) leaves `sandboxes/tests/test_projects/test_clean_room_docker.py` out by name, because that file needs real Docker and exercises the frozen step. The exclusion is declared as `FROZEN_TESTS` in `scripts/checks/registry.mjs`, and the check output names the file. The file stays in the repository, and the fake-based Clean-Room tests still run. The exclusion is not a skip. Re-enabling the Clean-Room Run removes it.

**Re-enabling.** Only by an operator decision. If the deploy later pulls an image built once from the commit, the Clean-Room Run could test that image instead of building its own, which would remove the extra build; that is not decided.
