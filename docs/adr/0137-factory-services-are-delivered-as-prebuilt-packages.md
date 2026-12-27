# Factory Services Are Delivered as Prebuilt Packages

**Status**: Accepted; implementation present; rollout/release remains operator-gated. Amends [ADR 0135](0135-app-template-as-separately-versioned-factory-features.md); extends [ADR 0136](0136-staging-credentials-are-delivered-only-to-the-staging-environment.md). How the packages are delivered is amended by [ADR 0141](0141-factory-packages-are-distributed-as-release-tarballs.md) (which supersedes the GitHub Packages probe recorded before implementation). Decision 7 (the skill replaces the project's own implementation) is amended by [ADR 0142](0142-the-factory-absorbs-better-practices-from-the-projects-it-connects.md): a Comparison comes first. **Superseded by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — Project Adoption, Implementation Comparison, Project Absorption and Factory Feature ownership are removed; existing rows remain untouched.

Software Factory is the developer of its projects. The code that provides a Factory Feature, such as the database layer, authentication, object storage, styling and the shared types, is Factory-Owned Code. It is identical in every project that adopts a given Feature Version, changed only in the factory, and delivered by upgrade. A project owns only its own logic, which keeps provisioning, verification, inventory and upgrades quick, and keeps a project open-sourceable like any other.

## Decisions

1. **Prebuilt packages.** Each service is a package: compiled JavaScript, type declarations and, where it has them, migrations. No TypeScript source ships, and projects need no `transpilePackages`. The packages are published on the public npm registry. Their scope name and the release workflow are decided separately, and nothing is published until the operator says so. A Feature Version is the package version.
2. **Project source imports `@repo/<service>`.** The project's `package.json` maps each name to the published package by alias, so project source is identical across operators and only the dependency lines name the scope.
3. **Payload files.** Files that must live inside the project ship in the feature's package and are copied in by an explicit sync command, at adoption and at each upgrade, never by an install script. They are the Dockerfile, the compose files, the workspace files and the Drizzle config. The compose files include the local service definitions. The verification step refuses to record a feature whose payload files differ from the package's version.
4. **Glue files are the project's.** A few short files differ per project because they combine the project's schema with the factory's: the database setup, the auth setup and the route files that re-export factory handlers. The connect skill writes them once at adoption from templates the package documents per version. A version that changes the glue contract ships a migration note.
5. **Factory tables have their own Postgres schema.** Tables the factory's services need, such as the authentication tables, live in a `factory` schema with a migration folder shipped in the package. The migrate runner applies factory migrations first and then the project's, which stay in the project's own schema and folder. The factory migrations' tracking table must not live in the `factory` schema, because Drizzle creates the tracking schema before the first migration runs.
6. **Local service definitions are factory-owned.** The database feature supplies the local Postgres definition at the Resource Plane's major version, and the object-storage feature supplies the local object-storage one, so anyone can clone a project and run it without factory access. A project whose local data is on another Postgres major version needs a dump and restore.
7. **The skill replaces the project's own implementation of a service** with the package and keeps the project's domain code: tables, queries, pages and tests. The common verification gate includes the project's own test suite, which fails only if it passed before the change.

## Evidence

A throwaway spike packed `theme`, `types`, `db` and `auth` as tarballs and installed them into a fresh Next 16 app against a real PostgreSQL 16 container.

- The alias install worked, and the lockfile recorded the version and integrity hash.
- Source-shipped packages failed in three ways: `transpilePackages` needed the real package names, not the alias; Turbopack could not resolve `./file.js` to `file.ts` from `node_modules`; and the consumer's typecheck covered the package source. Prebuilt packages avoided all three.
- The `factory` schema split worked. The project's `drizzle-kit generate` produced only its own tables with a correct foreign key into `factory.user`, and Better Auth's Drizzle adapter signed up and signed in with tables in a non-default schema.
- An upgrade that added a column to a factory table needed a one-line dependency change, applied exactly one new factory migration, and left the project's migrations untouched.
- The health route returned HTTP 200 with `checks.database` set to `ok`, and `degraded` with the database stopped. A sign-up allowlist accepted the allowed email and refused another with 403.

Not tested: Docker image builds, Expo, publishing to a real registry, TLS to the Resource Plane, and Tailwind class scanning inside package UI components.

## Considered Options

- **Copied directories with a factory upgrade tool.** Rejected: it needs a bespoke upgrade tool and tree comparison to detect drift, where a lockfile already records the version and `node_modules` cannot be edited.
- **Packages that ship TypeScript source.** Rejected for the three failures above.

## Consequences

- The factory takes on a release pipeline and a public registry identity, and a compromised publish token would reach every project at its next upgrade. Pinned lockfiles and reviewed upgrade pull requests limit that.
- Object storage gains a package, since the template has no storage code today.
- Moving a project's local database to the Resource Plane's major version is a one-time dump and restore.
