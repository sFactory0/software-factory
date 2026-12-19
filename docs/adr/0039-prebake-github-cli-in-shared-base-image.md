# Pre-bake GitHub CLI in Shared Base Image

**Status**: Accepted (Amends [ADR 0008](0008-unified-base-image-for-standard-and-vm-sandboxes.md), [ADR 0019](0019-prebake-docker-compose-v2-in-shared-base-image.md), [ADR 0025](0025-t3-code-server-and-agent-control-surface.md), and [ADR 0038](0038-centralized-org-credentials-and-in-repo-secrets.md)); amended 2026-12-19 to replace apt `gh` with the checksummed official release pinned to exact version `2.97.0` in the Image Manifest ([ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md), [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md), [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md)) and to omit the `Token:` line from `check-t3` (#642, #649).

## Context

Sandboxes running T3 Code (`--t3`/`--t3code`) execute agent workflows where coding agents (Antigravity, Claude Code, Codex, OpenCode) create pull requests, monitor review comments, inspect CI checks, and interact with repository issues. Furthermore, skills such as `t3dotgg/tstack` (`file-pr`, `babysit-pr`, `takeover`) rely directly on the GitHub CLI (`gh`).

While `shared/startup.sh` was previously configured in ADR 0038 to retain `GH_TOKEN` in `/etc/environment` and `~/.bashrc` specifically when `--t3` is passed, the GitHub CLI binary (`gh`) was not installed in the container image. As a result, agents and automated skills attempting to file or inspect pull requests failed with `command not found: gh`.

The acceptance originally installed Ubuntu 24.04's apt `gh` 2.45.0. That version predates the fix for GHSA-cg6r-mpgc-h9mm: `gh auth status` printed a fragment of the GitHub App installation token into sandbox transcripts (#642), and `gh pr edit` failed against GitHub's deprecated Projects (classic) GraphQL field (#649). Ubuntu 24.04's apt `gh` also floats with the distribution and cannot be held to one verified upstream release, so it satisfies neither requirement.

## Considered Options

- **Install the checksummed official release pinned to exact `2.97.0` in the Shared Base Image**: Accepted. The equality pin (not `>=`) lives once in `sandboxes/shared/image/manifest.yaml` as `versions.gh_version: "2.97.0"` with `versions.gh_sha256: "a2c9b8497e1f85b1ad0dfcb78b5a622e098801b8e461e459e88e1ee12f018112"`. Base install steps download `https://github.com/cli/cli/releases/download/v2.97.0/gh_2.97.0_linux_amd64.tar.gz`, verify its SHA-256 before extracting, install the executable at `/usr/bin/gh`, and remove the archive and extraction. `downloads.yaml` records the same official URL, SHA-256, size, and environment-image usage for `sandboxes/scripts/check_downloads.py`. This fixes both the token leak and `gh pr edit` through one deterministic artifact, preserves the `/usr/local/bin/gh` wrapper path and `factory_gh.py`'s `REAL_GH="/usr/bin/gh"`, and keeps the existing `/usr/bin/gh` references in `gitconfig` and `openshell-policy.yaml` valid.
- **Keep Ubuntu 24.04's apt `gh` 2.45.0 and change skill guidance to `gh api --method PATCH` or intercept `gh pr edit` in the wrapper**: Rejected. The wrapper owns only the launch capability exchange (ADR 0202, ADR 0219), the upstream CLI already fixes `gh pr edit`, and changing guidance leaves the token-leak version installed.
- **Use a `>= 2.97.0` constraint**: Rejected. A floating minimum is not one checksummed artifact; an exact equality pin is deterministic and changes the Image Manifest fingerprint when bumped.
- **Download and install `gh` at sandbox startup**: Rejected because downloading packages at startup introduces latency and external network failure modes to sandbox startup, and leaves a launch building tools instead of using the published image.
- **Install only in the incremental T3 Code layer (`build_sandbox_image(t3=True)`)**: Rejected because GitHub CLI is universally useful across all developer workflows (interactive SSH sessions, OpenCode, Antigravity CLI, issue tracking) and diverging image definitions fragments Modal layer caching parity between Standard and VM Sandboxes.

## Decisions

1. **One equality pin in the Image Manifest.** `versions.gh_version: "2.97.0"` and `versions.gh_sha256` in `sandboxes/shared/image/manifest.yaml` are the one authority; `VERSION_CONTEXT` derives the official tarball URL and the base install renders download, SHA-256 verification, extraction, installation at `/usr/bin/gh`, and cleanup. A version bump edits the manifest and its `downloads.yaml` resource, changes the environment image fingerprint, and requires the Development Sandbox Environment Image workflow to publish the new image by manual dispatch (ADR 0201, ADR 0221). A launch never builds the image and refuses until the new fingerprint is public; relaunch a sandbox to receive the new `gh`.
2. **Preserve the wrapper contract.** `/usr/local/bin/gh` remains the ADR 0202 launch-capability wrapper and execs `REAL_GH="/usr/bin/gh"`; the pinned official binary replaces the apt binary at that path, so `gitconfig`, `openshell-policy.yaml`, and the wrapper need no path change.
3. **Defense-in-depth output omission in `check-t3`.** `/usr/local/bin/check-t3` filters the `Token:` line from `gh auth status` output while preserving account and `Token scopes:` reporting and keeping the check non-fatal. This guards sandbox transcripts independently of the upstream CLI fix (GHSA-cg6r-mpgc-h9mm fixed in `gh` 2.97.0).

## Consequences

- `gh` is removed from the base apt packages; the Shared Base Image downloads and checksum-verifies the official 2.97.0 release and installs `/usr/bin/gh` during its base build.
- `downloads.yaml` declares the `gh-cli` archive resource with the official URL, SHA-256, and size; `sandboxes/scripts/check_downloads.py --id gh-cli` probes it before a build.
- The generated tooling table in `docs/architecture/runtimes.md` includes GitHub CLI `2.97.0` from the manifest, and the System Map wrapper summary names the pinned official binary.
- `check-t3` reports `gh --version`, account status, and `Token scopes:` while omitting any `Token:` line and never failing startup inspection when auth status is unavailable.
- All sandboxes (Standard, VM, OpenShell, and Docker Cloud) carry the GitHub CLI binary from the one published environment image; image publication and the live checks remain manual operator steps (ADR 0201/0221).

## Verification

- `sandboxes/tests/test_image_golden.py` and `test_image_run_commands_golden.py` pin the base install commands (download, SHA-256 verification, extraction, `/usr/bin/gh` installation, cleanup) and the apt package list without `gh`.
- `sandboxes/tests/test_gh_factory.py` checks the manifest pin and that `/usr/local/bin/gh` still wraps `REAL_GH="/usr/bin/gh"`; `sandboxes/tests/test_downloads.py` checks the `gh-cli` registry resource agrees with the manifest pin.
- `sandboxes/tests/test_sandbox/test_startup_split_proof.py` records the `check-t3` line delta without editing the frozen monolithic baseline; a behavioral test runs the T3 inspector stage with a fake `gh` and asserts account and `Token scopes:` remain while no token material or `Token:` line is emitted.
- `sandboxes/tests/test_openshell/test_image.py` covers the same shared Dockerfile for OpenShell, and `python -m sandbox.docgen --check` covers the generated tooling table.
- Live verification is operator-run after the image is published: relaunch a sandbox from the new digest, confirm `gh --version` reports 2.97.0, `gh auth status` emits no token fragment, and `gh pr edit` works.
