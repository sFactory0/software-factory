# Factory Packages Are Distributed as Release Tarballs

**Status**: Accepted; implementation present; rollout/release remains operator-gated. Supersedes the GitHub Packages decision that was recorded and dropped before implementation, and amends [ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md) (decision 1: how the packages are delivered). **Superseded by**: [ADR 0246](0246-remove-project-adoption-and-factory-feature-ownership.md) — Project Adoption, Implementation Comparison, Project Absorption and Factory Feature ownership are removed; existing rows remain untouched.

[ADR 0137](0137-factory-services-are-delivered-as-prebuilt-packages.md) delivers Factory-Owned Code as prebuilt packages imported as `@repo/<service>`. It named the public npm registry, and the GitHub Packages decision named a different registry, whose installs need a token. The operator chose a third way: no registry. Each package is the tarball that `npm pack` produces, attached to a GitHub Release, and a project depends on its URL. Everything else in ADR 0137 stands: the packages are prebuilt, projects import `@repo/*`, a Feature Version is the package version, and nothing is released until the operator enables it.

## Decisions

1. **A release is a tarball.** Pushing the tag `app-template/<name>/vX.Y.Z` makes the release workflow build, test and pack that package (the checks of ADR 0137 stay: tag, `package.json` and registry versions agree, and the tarball holds no TypeScript source). It then attaches the tarball to a GitHub Release of `sFactory0/software-factory` for that tag. The workflow never replaces an existing release or asset, so a version's bytes are fixed once released. If GitHub cannot serve a download URL for a tag with slashes, the release tag may be `app-template-<name>-vX.Y.Z` instead, and the registry records whichever is used.
2. **The registry says where.** `app-template/features.json` gains a `distribution` block that records the repository, the tag template and the asset name template, so the tarball URL of any feature version is computed from it: `https://github.com/sFactory0/software-factory/releases/download/<tag>/<asset>`. Package names stay `@software-factory/<name>`. They are identifiers inside the tarball, not a claim on any registry's scope, and `repository.url` in each `package.json` keeps the public mirror of `AGENTS.md`.
3. **A project depends on the URL.** Its `package.json` maps the alias to the tarball: `"@repo/web": "https://github.com/sFactory0/software-factory/releases/download/.../web-1.0.0.tgz"`. Project source is unchanged. No `.npmrc`, no token and no registry configuration are involved, so an install is anonymous while the repository is public. Upgrading a feature is changing that URL, which the factory does through a reviewed pull request; there are no semver ranges.
4. **The lockfile is the integrity guard.** The lockfile records the URL and a `sha512` of the tarball, and a changed tarball fails the install. This needs a package manager that records both: npm 11 and pnpm 12 do. **The template moves to pnpm 12** (12.25.1 was tested), because pnpm 10.31 records only the hash and then cannot reinstall from its lockfile, and pnpm 10.18 and older record only the URL.
5. **Attestation.** The release workflow attaches GitHub's build-provenance attestation to each tarball, so anyone can check with `gh attestation verify` that the file was built by that workflow from that commit. Installing does not check it.
6. **Publishing stays off until enabled.** The release job runs only when the repository variable `APP_TEMPLATE_PUBLISH` is exactly `true`; otherwise the workflow still builds, tests and packs and keeps the tarball as a workflow artifact, and creates no release. The build job has read-only permissions; only the release job can write contents, and it is the only one that can.
7. **The way back.** Project source imports `@repo/*`, so only dependency lines name where a package comes from. Moving to a registry later, or mirroring the files on the Factory Host, changes the dependency lines and the release workflow, and rewrites each project's lockfile entry once.

## Evidence

Run locally on 2026-12-02 with the real packed `web` package behind a throwaway HTTP server, and with a public tarball (SheetJS) as a control.

- npm 11 and pnpm 12.25.1 installed `"@repo/web": "<url>.tgz"` and the import worked. The lockfile of each recorded the URL and a `sha512`. A clean-directory reinstall from the lockfile worked (`npm ci`, `pnpm install --frozen-lockfile`, fresh store), and the same URL serving different bytes failed with an integrity error in both.
- pnpm 10.31.0 recorded the hash and no URL, and a clean frozen reinstall failed with a 404 from the npm registry, for our tarball and for the public one. pnpm 10.18.3 reinstalled but recorded no hash.
- A server that answers with a 302 to a signed, extension-less URL on another host, as GitHub release downloads do, installed correctly with npm 11 and pnpm 12.25.1. The lockfiles kept the original URL.
- Earlier probes showed why the alternatives lose. GitHub Packages refuses anonymous installs even for a public repository: a throwaway workflow published two probe versions there with its own `GITHUB_TOKEN` and `packages: write`, installed one under an alias, and deleted both again; the package document and the tarball answered anonymous requests with `401`, and an anonymous `npm install` failed with `E401`. Installs also needed a classic `read:packages` token in `NODE_AUTH_TOKEN` through a payload `.npmrc`, which a fine-grained token could not replace. `npm install github:owner/repo#path:...` ignores the subfolder under npm and installs the whole repository with an `ssh://` URL in the lockfile, and under pnpm needs build scripts allowed and then fails with `tsc: not found`. JSR rejects `db` and `auth` as "slow types", and ships only source reachable from the entry points.

- The first release, cut on 2026-12-02 (issue #208), confirmed it on GitHub. The five packages were released at 1.0.0 by the release workflow, with tags such as `app-template/web/v1.0.0`; a tag with slashes serves its download URL, so the tag template stays as it is. `gh attestation verify` passes for every tarball (signed by `app-template-release.yml` from the tagged commit). With no token, npm 11 and pnpm 12.25.1 installed all five from their real URLs under `@repo/*`, and a reinstall from the lockfile in a clean directory with a fresh cache or store worked; the installed packages carried their `payload/` folders.

Not tested: yarn and bun; a Docker build that downloads the real release URLs (the integration tests build from locally served tarballs); the factory's own `sandboxes/shared/image.py`, which still pins pnpm 10.31.0 for sandboxes.

## Consequences

- Installs need no credential, which restores principle 6 of `VISION.md`, as long as `sFactory0/software-factory` stays public and keeps its name. Making it private, or renaming it, breaks every project's installs until their URLs are rewritten.
- Each project install downloads from github.com. The factory has no server to run for packages, and no publish token to protect.
- There is no automatic update tooling; `detect` reports a project as behind from the registry's versions, and upgrades are pull requests the factory opens.
- The template, its Dockerfile and the CI workflows that run the template's pnpm move to pnpm 12.
- The GitHub Packages scope (`@sfactory0`), `NODE_AUTH_TOKEN`, `.npmrc` payload and classic token requirement are all dropped.

## Considered Options

- **GitHub Packages.** Rejected: anonymous installs are refused, so every environment needs a classic personal access token.
- **The public npm registry.** Deferred, not rejected: it is the way to get semver ranges and update tooling, and the `anv-sf` organization is claimed for it.
- **JSR.** Rejected: it rejects `db` and `auth` for inferred types, and likely drops the SQL, YAML and CSS files the packages ship.
- **Installing from the Git repository.** Rejected: it builds at install time, cannot select a subfolder under npm, and ties each install to the whole repository.
- **Hosting the same tarballs on the Factory Host.** Deferred: it makes every install depend on one machine being up, needs a public path past the dashboard's authentication and a stored upload credential, and moving it rewrites every lockfile. GitHub Releases give the same files without a server.

## Amendment (2026-12-09): the release is manually dispatched

[ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md) makes every workflow in this repository manual-dispatch only. The tag `app-template/<name>/vX.Y.Z` is still the release identity, and the build job still checks it, but pushing the tag no longer starts the workflow. The operator pushes the tag, then dispatches `app-template-release.yml` with `tag` set to it. The build, attestation, no-replace and `APP_TEMPLATE_PUBLISH` rules are unchanged.
