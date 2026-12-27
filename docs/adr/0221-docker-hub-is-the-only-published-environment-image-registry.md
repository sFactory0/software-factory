# Docker Hub Is the One Published Registry for the Environment Image

**Status**: Accepted (operator decision, 2026-12-18; amends [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) decisions 1, 5, 7 and 8, [ADR 0210](0210-docker-cloud-sandboxes-are-a-third-sandbox-backend.md) decisions 2, 9 and its alternatives and consequences, [ADR 0215](0215-one-click-deploys-the-whole-factory-stack.md) for environment-tag checks, and [ADR 0218](0218-official-release-channel-and-consumer-deployments.md) decisions 2 and 3 for the environment entries). **Amended 2026-12-20**: the host-fallback retirement leaves the Official Release manifest and CI list unchanged. They were the 9 images left after [ADR 0225](0225-retire-automations-and-testing-from-the-core-factory-stack.md) removed `automation-worker`, `automation-runtime`, and `testing-runner`, including `dashboard-web` for Staging and Installed Local Factory and `deployer-web`. `deployer-web` publication was a separate future decision until the 2026-12-25 amendment below retired it, and the Official Release manifest now lists the 7 required images ([ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), 2026-12-25 amendment).

ADR 0201 published the Development Sandbox Environment Image to GHCR and ADR 0210 copied the same digest from GHCR to Docker Hub so Docker Cloud could pull it. Two registries and two copy paths (the optional CI mirror and the Factory Host **Publish sandbox image** flow) let a launch depend on a per-host saved repository and duplicated the digest lookup. The same image already works on Modal: `modal.Image.from_registry` pulls public Docker Hub images, the image is built for `linux/amd64`, and the Docker Hub copy has the same content digest as the GHCR original.

## Decisions

1. **Docker Hub is the sole published environment repository.** The Development Sandbox Environment Image is `docker.io/<namespace>/software-factory-environment` with the tag `env-<fingerprint>`. The namespace comes from one declared value (`DOCKERHUB_OWNER` at runtime, `DOCKERHUB_USERNAME` in CI, with `youngmahesh` as the public official default). Both variants, the default layers and the layers with `modal_tooling`, live in that one repository under their own fingerprint tags. Modal, OpenShell, and Docker Cloud resolve the same repository and tag through one anonymous Docker Hub digest lookup in `shared.image._registry`.
2. **CI pushes the image directly to Docker Hub.** The Environment Image workflow, the shared `environment-image` action, and the `factory` stack of the Container Images workflow build once and push directly to the Docker Hub reference they resolve. They authenticate with the repository's `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` secrets. A tag that already exists is never overwritten, and the existing smoke checks run against the pushed Docker Hub image.
3. **No GHCR environment image and no mirroring.** The environment image is not pushed to GHCR. The CI **Mirror to Docker Hub** step is removed. The Factory Host **Publish sandbox image** flow is removed with it: the `/api/docker-login/publish` routes, the Dashboard panel and client, the GHCR-to-Docker-Hub manifest copy, the Hub PAT exchange, and the `docker_image_repository` Host Configuration key. The Docker Connection remains only for Docker Cloud API access; it holds no publishing PAT field.
4. **All launch, release, and deploy checks use the one repository.** A launch resolves the Docker Hub digest by the Image Manifest fingerprint and refuses when the tag is missing or the registry cannot answer; a launch never builds. Official Release manifests pin the Docker Hub repository and digest for `environment-default` and `environment-modal`, while the other ten factory images stay on GHCR. Release publication, release verification, artifact resolution, and `ensure_factory_images` resolve environment entries through Docker Hub and stack images through GHCR. `plan` artifacts derive the environment repository from the same Docker Hub namespace value.
5. **Pulls are anonymous public pulls.** Public Docker Hub pull limits apply: unauthenticated pulls are limited per IPv4 address or IPv6 /64 subnet, and Docker warns that shared third-party platform egress can be throttled. The design accepts that now and verifies one Modal, one OpenShell, and one Docker Cloud launch from the same digest; authenticated Modal pulls through a Modal registry Secret are a follow-up only if throttling appears.

## Alternatives

- **Keep GHCR as the source and mirror to Docker Hub.** Rejected. It keeps two registries, the per-host publication flow, and a saved repository setting that can lag the revision, which is what this decision removes.
- **Publish to both registries directly from CI.** Rejected. Both copies can drift in visibility or retention and every backend would still need a registry choice; Docker Cloud requires Docker Hub, and Modal and OpenShell can pull the same Docker Hub image.
- **Move the factory stack images to Docker Hub too.** Rejected. Modal, OpenShell, and Docker Cloud never pull those ten images, so moving them adds Docker Hub credentials and release-manifest churn without a backend requirement.

## Consequences

- Publishing the environment image now requires Docker Hub repository secrets in the owning repository. Forks and Source Deployment Mode operators set their own `DOCKERHUB_USERNAME`, `DOCKERHUB_TOKEN`, and `DOCKERHUB_OWNER`; Consumer Deployment Mode uses the manifest's pinned environment repository and needs no credential.
- The Docker Hub repository must remain public. The operator makes a new repository public once, as ADR 0201 previously required for the GHCR package.
- Docker Hub rate limits may throttle unauthenticated Modal pulls from shared egress; a live launch verifies this, and authenticated pulls remain a possible follow-up.
- `DOCKERHUB_OWNER` joins the Deployment Configuration and `.env.example`; consumer onboarding scrubs a stale value. The **Sandbox Image Publication** term and the `docker_image_repository` key are retired.

## Verification

- `sandboxes/tests/test_openshell/test_registry.py` and `test_docker/test_registry.py` cover the one Docker Hub anonymous digest lookup.
- `sandboxes/tests/test_openshell/test_image.py`, `test_image_workflow.py`, and `test_docker/test_launch_request.py` cover the Docker Hub reference, both published variants, direct push, no-overwrite, and the absence of mirroring or a saved repository.
- `sandboxes/tests/test_docker/test_auth.py` and the Dashboard tests cover the Docker Connection without publishing state.
- `sandboxes/tests/test_ghcr_images.py`, `test_deployment_artifacts.py`, `test_deployment_stack_plans.py`, `test_release_channel.py`, `test_release_deployment.py`, `test_official_deploy_paths.py`, and `test_onboarding.py` cover environment-tag checks and manifest entries on Docker Hub with stack images on GHCR.
- Live verification launches one Modal, one OpenShell, and one Docker Cloud sandbox from the same published Docker Hub digest.
- The operator-run manual live probe for future Docker Hub backend changes is documented in [Docker Hub environment image publication](../guides/deployment-backend.md#docker-hub-environment-image-publication).

## Amendment (2026-12-25): deployer-web publication is retired

The deferred question about publishing `deployer-web` is resolved: the image is retired and no longer published ([ADR 0200](0200-dashboards-use-an-authenticated-host-api-and-saved-provider-snapshots.md), 2026-12-25 amendment). The Docker Hub environment-image decisions above are unchanged. The Official Release manifest pins the two Docker Hub environment variants and five GHCR stack images.

## Amendment (2026-12-26): GHCR stack-image failures fail closed with a named error

Decision 4's split stands: stack images are checked on GHCR and environment tags on Docker Hub. The live GHCR stack-image check is `ensure_stack_images`. A GHCR pull-token or manifest failure that is not a 401 or 403 refusal now raises `GhcrRegistryError` before the host's stack is pulled or started, as [ADR 0218](0218-official-release-channel-and-consumer-deployments.md) (2026-12-26 amendment) records. The Docker Hub environment checks and their errors are unchanged.

**Dated note (2026-12-27), factual; the decision is unchanged.** In artifact resolution, the Docker Hub pull-token request (`_registry_token` in `sandbox/deployments/_artifact_resolution.py`) now raises the shared `RegistryError` for every error status, for a transport error, and for a 200 response whose body is not JSON or has no token. Those failures were previously raw `httpx` errors, a `ValueError`, or a bare `RuntimeError`. `_manifest_digest` no longer re-wraps `RegistryError` as a `RuntimeError`. The Docker Hub environment-tag checks in `shared.image._registry` are unchanged.
