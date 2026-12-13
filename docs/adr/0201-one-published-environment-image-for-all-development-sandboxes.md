# ADR 0201: One Published Environment Image for Every Development Sandbox

**Status**: Accepted; implemented 2026-12-13 (amends [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md) decision 4 and [ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md); replaces the retired OpenShell-only image record and records its digest-pull rules here; applies principles 1, 8, and 12 of `VISION.md`).

ADR 0162 made the Image Manifest the one authority, but Modal and OpenShell each interpreted it with a separate builder. Two builders can drift in ways the manifest does not show: a path rewrite, a skipped package, or a different home directory produces environments that claim the same revision but differ in what an agent can run. The manifest was shared; the artifact was not. The operator asked for both backends to have the same environment.

## Decisions

1. **One image, built from one Dockerfile.** The image is `ghcr.io/<owner>/software-factory-environment` with the tag `env-<fingerprint>`. The fingerprint is a sha256 over the generated Dockerfile and every file the image copies from `sandboxes/shared/`, `scripts/`, `sandboxes/scripts/`, `app-template/`, and `sandboxes/sandbox/`. Bytecode and OS metadata are excluded; inside a git work tree so is every file git does not track (amended 2026-12-13), so generated output such as `dist/` never changes the tag. Permission bits count because `COPY` keeps them. A changed manifest, startup script, skill, helper, App Template, or sandbox runtime selects a new fingerprint. The runtime policy `openshell-policy.yaml` is excluded because it travels in the launch command, written for `openshell sandbox create --policy` and never baked into the image, so editing it publishes nothing.
2. **The image is root-based and carries both homes.** Modal always runs containers as root (uid 0), and it ignores an image `USER`, so the image is built as root with `/root` as its home and declares `USER 1000:1000` for OpenShell. OpenShell's policy also selects uid 1000; the image carries a complete `/sandbox` home, copied from `/root` after every optional layer has run. Large shared caches live outside both homes (`/opt/opencode`, `/opt/ms-playwright`, `/opt/modal-env`, `/opt/android-sdk`), so the second home does not duplicate them. The image includes the base apt packages, the unconditional layers (`t3_opencode`, `browser`, `t3_runtime`), the staged tools and skills, `/opt/app-template`, and `/opt/sandboxes`.
3. **Modal pulls the same digest.** `build_sandbox_image` resolves the tag anonymously, pins the pull to the registry digest, and adds only what is specific to Modal: a small adapter that runs `/opt/t3/t3 browser setup` as root, and the optional capability layers (`modal_tooling`, `react_native`, `xfce`) that the Launch Options request. The unconditional layers are never installed twice.
4. **OpenShell pulls the same digest.** No separate OpenShell image and no device build. The policy runs uid 1000, its startup uses `/sandbox`, and it skips the root-only services (SSH and the Docker daemon). The Docker and SSH packages exist in the image because Modal needs them; OpenShell's policy does not start them, and Docker-in-sandbox stays outside its scope. The OpenShell startup keeps disabling Chrome's sandbox because its unprivileged container cannot load the AppArmor profile Modal's adapter writes.
5. **CI builds by hand and never overwrites a tag.** `.github/workflows/openshell-image.yml` (renamed in prose to the Development Sandbox Environment Image workflow) runs only by `workflow_dispatch` (ADR 0179) with a `commit` input. It writes the build context with `modal-sandbox openshell context`, builds `linux/amd64`, smoke-checks both homes and the staged runtime, and pushes the tag. A tag that already exists is never overwritten. Two variants are published: the default layers and the layers with `modal_tooling`, each with its own fingerprint.
6. **A launch never builds and fails closed when the image is missing.** The registry lookup moves to `shared.image._registry`, so both launchers use one anonymous digest check. A missing or non-public tag refuses the launch and names the workflow to run. A registry fault refuses it as "could not be checked", never as missing. A device neither builds nor downloads a build context: the route that served one is removed, and the device pulls the published digest and reuses a locally cached image.
7. **The image is public and holds only tracked factory software.** Anonymous pulls need no credential. It holds no project source, no Factory Host or Resource Plane values, and no operator credentials. The Workstation Context and the repository checkout stay launch-time. A new GHCR package may start private, so the operator sets its visibility to public once.

## Alternatives

- **Keep two builders and compare their outputs in tests.** Rejected. The builders can still drift in ways the tests do not model, and the published artifact would not be the one Modal runs.
- **Publish a root image and an OpenShell adapter image derived from it.** Rejected for this scope. It adds a second artifact and a second digest to pin, while the dual-home image already carries both layouts without duplicating the large caches.
- **Make Modal consume the non-root OpenShell image directly.** Rejected. Modal ignores `USER`, but its startup expects `/root`; the image would need a per-launch relocation layer, and that layer would no longer be the verified artifact.
- **Build the environment inside a Development Sandbox and push.** Rejected, as in ADR 0177: a Standard Sandbox cannot run Docker, and an agent-built image is not proven to match the verified commit.
- **Keep the Modal SDK builder as a fallback when the tag is missing.** Rejected. A fallback would silently run a different environment from the one the manifest revision names, which is the drift this decision removes.

## Consequences

- A change to any build input needs the Environment Image workflow to run for the new commit before a launch from it can succeed. The launch error names the workflow.
- The first launch after a publish pulls the image; later launches of that fingerprint reuse it. Image size and cold/warm timings are operator evidence after the first publish.
- Modal's previously cached SDK layers are no longer used for a fresh launch; the published image's layers are cached by Modal instead. Snapshot launches still restore the image id they captured.
- The image is larger than the old OpenShell-only image because it includes the Docker packages, SSH configuration, App Template, and the sandbox runtime. OpenShell carries them without running the services it excludes.
- Apt packages float until a fingerprint changes. Pinning apt is a separate decision.
- GHCR storage and transfer were free when ADR 0177 was written; retention is not automated.
- The OpenShell policy still allows the Factory Host origin only when a launch carries a GitHub capability (ADR 0202); the image itself contains no Factory address.

## Verification

- `sandboxes/tests/test_openshell/test_image.py` covers the shared Dockerfile, both homes, the shared caches, the fingerprint, the build context, the tag, and the policy injection.
- `sandboxes/tests/test_sandbox/test_image_golden.py`, `test_image_run_commands_golden.py`, `test_image_layers_pin.py`, and `test_startup_in_image.py` pin the generated base commands and the Modal adapter/optional layers.
- `sandboxes/tests/test_sandbox/test_config_and_staging.py` checks that the unconditional layers are not applied twice and that only Modal-specific optional layers run on top.
- `sandboxes/tests/test_openshell/test_launch.py` and `test_launch_script.py` cover the digest pull, the local tag, and the unchanged policy handoff.
- `sandboxes/tests/test_openshell/test_image_workflow.py` pins the manual trigger, both variants, the reference the CLI prints, and the no-overwrite check.
- Live verification is operator-run: dispatch the workflow on `main`, set the package to public, then launch one Modal sandbox and one OpenShell sandbox from the same commit and compare their tool versions.
