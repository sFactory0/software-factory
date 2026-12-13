# ADR 0192: OpenShell Environment Images Are Published Ahead of Use and Pulled by Digest

**Status**: Accepted; implemented 2026-12-12 (amends [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md) decision 4 and its consequence on device-side builds; builds on [ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md), [ADR 0177](0177-hosted-apps-are-deployed-from-an-image-built-once-in-ci.md), and [ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md); amended by [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) for the repository name, the shared artifact, and the moved digest lookup).

An OpenShell sandbox on a Trusted Device starts from the Image Manifest's toolset. ADR 0189 built that toolset with `docker build` on the device. The launcher ran the build on every launch, although ADR 0189 described later launches as reusing the tag. Each launch also made the Factory Backend assemble a build context and the device download it, so a launch paid for the apt installs, the T3 archive, and the tool downloads before it reached `openshell sandbox create`.

ADR 0177 settled the same shape for hosted apps: build once in CI, pull a pinned image on the target. The factory's own images already come from GHCR under manual dispatch (ADR 0179).

## Decisions

1. **One published image per fingerprint.** The image is `ghcr.io/<owner>/software-factory-openshell` with the tag `env-<fingerprint>`. The fingerprint is a sha256 over the generated Dockerfile and every file the image copies from `sandboxes/shared/`, `scripts/`, and `sandboxes/scripts/`. Bytecode and OS metadata are excluded, and permission bits count because `COPY` keeps them. A changed startup script, skill, helper, or Image Manifest entry selects a new fingerprint. The runtime policy `openshell-policy.yaml` is excluded: it is delivered at launch, so editing it publishes nothing. Two variants are published, the default layers and the layers with `modal_tooling`. Each has its own fingerprint because its Dockerfile differs.
2. **CI builds, by hand.** `.github/workflows/openshell-image.yml` runs only by `workflow_dispatch` (ADR 0179) with a `commit` input. It writes the same build context the factory uses (`modal-sandbox openshell context`), builds `linux/amd64`, smoke-checks the image, and pushes it. A tag that already exists is never overwritten: the workflow stops and says so. The manifest does not pin apt packages, so a published image's packages are fixed by its fingerprint. A refresh is a change to a build input.
3. **A launch never builds.** The Factory Backend resolves the tag anonymously, through `sandbox.openshell._registry`, to the manifest digest the registry reports. A missing or non-public tag refuses the launch and names the workflow to run. A registry fault refuses it as "could not be checked", never as missing. The device runs `docker pull <repository>@<digest>` only when no local image carries that digest, then tags it `software-factory-openshell:<digest>` for `openshell sandbox create --from`. A second launch of the same fingerprint reuses the cached image.
4. **The policy travels in the launch command.** The device no longer downloads a build context, so the device route `/api/device-access/openshell-image` and its one-time token store are removed. The OpenShell policy is written to a temporary file for `--policy`, encoded inline.
5. **The image is public and holds only tracked factory software.** Anonymous pulls need no device credential. The image contains the files under `sandboxes/shared/`, `scripts/`, and `sandboxes/scripts/`, which the public repository already tracks, plus the pinned public tool releases. It holds no project source, no Factory Host or Resource Plane values, and no operator credentials. The Workstation Context and the repository checkout stay launch-time. A new GHCR package may start private, so the operator sets its visibility to public once.
6. **Amends ADR 0189.** Decision 4's device-side build is replaced by decisions 1 to 4 above. Its consequence that the first launch on a device builds the image no longer holds. The shared Image Manifest and the manual dispatch rule are unchanged.

## Alternatives

- **Keep the device build and cache layers.** Rejected. The build still runs, and a cold device still installs and downloads everything.
- **Build in a Development Sandbox and push.** Rejected, as in ADR 0177: a Standard Sandbox cannot run Docker, and an agent-built image is not proven to match the verified commit.
- **Name images by commit SHA.** Rejected. A docs-only commit would require a new build. The fingerprint lets an unchanged environment reuse its image across commits.
- **Build when a launch finds the image missing.** Rejected. A launch would start a long build and hold its Trusted Device. The launch explains what to publish instead.
- **A private package with a device credential.** Rejected. It would put a registry credential on every device for software that is already public.

## Consequences

- A device's first launch of a fingerprint downloads the image; later launches of that fingerprint start from the local copy. Cold-pull and warm-start timings, and the image size, are not yet measured; they are the operator's evidence after the first publish.
- A change to any build input (manifest, startup script, skill, helper) needs the workflow to run for the new commit before a launch from it can succeed. The launch error says so.
- The workflow cannot be started from a branch before it exists on the default branch (ADR 0179). The first publish happens after this change is merged.
- Apt packages float until a fingerprint changes, so two images with different fingerprints can differ in packages the manifest does not pin. Pinning apt is a separate decision.
- GHCR storage and transfer were free when ADR 0177 was written (2026-12-09), and that may change. Each published tag is one image per variant; retention is not yet automated.
- `sandboxes/shared/antigravity_client.py` carries an obfuscated OAuth client secret. It is tracked in the public repository, so publishing the image adds no disclosure, but whether that secret belongs in a public artifact is a separate review.

## Verification

- `sandboxes/tests/test_openshell/test_image.py` covers the fingerprint: it follows content and permissions, ignores bytecode, names the layer set, leaves the policy out, and the build context holds no bytecode.
- `sandboxes/tests/test_openshell/test_registry.py` covers the anonymous digest lookup against a scripted registry: a published digest, a missing or private tag as unpublished, server and token faults as errors, and a network failure that reports only the exception kind.
- `sandboxes/tests/test_openshell/test_launch.py` covers the launch decision: a published digest is pulled and tagged, an unpublished image or a registry fault refuses before any device command runs, and no `docker build` remains.
- `sandboxes/tests/test_openshell/test_launch_script.py` runs the generated device script in bash against fake `docker` and `openshell` binaries. A first launch pulls and tags once, a second launch reuses the local image, OpenShell receives the policy unchanged, and a failed pull stops before any sandbox is created.
- `sandboxes/tests/test_openshell/test_image_workflow.py` pins the workflow's manual trigger, both variants, the reference the CLI prints, and the no-overwrite check. The trigger rule is also covered for every workflow by `sandboxes/tests/test_github_workflows.py`.
- Live verification is operator-run: dispatch the workflow on `main`, set the package to public, then time one cold and one warm Trusted Device launch.

## Amendment (2026-12-13): the image is shared with Modal

[ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) replaces the OpenShell-only repository with the shared `software-factory-environment` image, which both backends pull by digest. Decision 1's content list grows to include `app-template/` and `sandboxes/sandbox/`, so the image also carries the App Template and the factory runtime; the fingerprint covers both. Decision 3's digest lookup moves to `shared.image._registry` so Modal and OpenShell share one anonymous check. Decision 5's "image is public and holds only tracked factory software" is unchanged. The policy remains launch-time configuration.
