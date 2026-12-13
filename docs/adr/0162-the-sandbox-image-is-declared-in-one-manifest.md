# The Sandbox Image Is Declared in One Manifest

**Status**: Accepted and implemented; amended by [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) on 2026-12-13, which replaces the two builders with one published environment Dockerfile. Amends [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) decision 1 for this fact, and applies it to [ADR 0008](0008-unified-base-image-for-standard-and-vm-sandboxes.md), [ADR 0150](0150-launch-options-are-declared-once.md) and [ADR 0157](0157-sandbox-startup-scripts-live-in-a-hidden-directory.md). **Amended 2026-12-12 by [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md):** the same manifest also feeds the OpenShell OCI image builder, so decision 2's "exact shell strings Modal caches" remains true for Modal while a second interpreter renders the same declarations for a non-root Docker image.

The Shared Base Image and its optional layers already had a declarative core: the `TOOLS` table in `shared/image/_tools.py`, the pinned versions in `_versions.py`, and the layer table in `_sandbox.py`. But the same image was described across four Python modules, and installs were partly hand-written shell in `_base.py`. A maintainer reviewing "what is in the sandbox image" had to read code and reconstruct the layer order. The `Tool` table also could not express apt packages, install steps, environment or optional layers, so those facts stayed outside it.

[ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) decision 1 prefers plain typed data in Python and allows a data file only when a consumer that is not Python reads it. This ADR records an exception for the image manifest: it is maintainer-edited data with long shell commands, comments explain why a package or step exists, and the documentation block and release packaging read it. The Orchestration Spec is the earlier exception ([ADR 0155](0155-the-orchestration-spec-declares-how-agents-and-subagents-work.md)).

## Decisions

1. **One YAML manifest is the source of truth.** `sandboxes/shared/image/manifest.yaml` declares `versions`, the `base` image, and every optional `layer`. It is the only place a maintainer edits a tool, package, version, install step, staged file, alias or layer rank. The manifest ships as package data and therefore rides in the final layer that stages `sandboxes/shared`; editing it rebuilds that layer, not the earlier command layers.
2. **Python is a typed loader and interpreter.** `_manifest.py` validates the document with Pydantic in strict mode and rejects a duplicate YAML key before validation. `_render.py` turns typed install steps into the exact shell strings Modal caches. `_base.py`, `_tools.py`, `_versions.py` and `_sandbox.py` expose the manifest through the existing public `shared.image` names, so no caller changes.
3. **Typed steps for the common installs, `run:` for the rest.** `node`, `corepack`, `download`, `npm_global`, `uv`, `uv_tool`, `symlink` and `python_constant` cover the versioned installs, so a pin appears once under `versions`. A `run` step is literal shell for the irreducible parts (SSH configuration, `sed` patches, SDK commands). A `template` step substitutes `{{ name }}` from `_versions.py` for computed values such as the T3 tarball URL.
4. **Computed values and byte patches stay in Python.** T3 and Antigravity URLs, the release identifier, the installer JSON blobs and `T3_PATCH_SCRIPT` are derived in `_versions.py` and `shared/t3_patches.py`; the manifest references them. A byte patch is not a declaration.
5. **The compiled commands do not change.** The golden command literals of `test_image_golden.py`, `test_image_run_commands_golden.py` and the eight layer combinations of `test_image_layers_pin.py` stay as they were. Passing them means every command layer is reused; updating one of them to fit the manifest is a defect. The final layer that copies `sandboxes/shared` rebuilds once because the package gains the manifest and its loader.
6. **Optional layers are in the same manifest.** `build_sandbox_image` still applies the layers in `rank` order and the Launch Option registry still decides which layers an option adds ([ADR 0161](0161-sandbox-tooling-follows-the-target-repository.md) still decides the defaults of a fresh launch). Moving a layer's commands into the manifest changes neither its rank nor its text.
7. **Documentation derives from the manifest.** The `image-tools` Generated Block of [`docs/architecture/runtimes.md`](../architecture/runtimes.md) lists the pinned tools and apt packages. `python -m sandbox.docgen` rewrites it, and the normal test run fails when it is stale ([ADR 0148](0148-factory-facts-are-declared-once-in-tables.md) decision 4).

## Alternatives

- **Keep the Python tables and generate a YAML view.** Rejected: the YAML would be a report, not the definition, so a maintainer would still edit Python to change the image.
- **A Dockerfile or `devcontainer.json`.** Rejected: Modal's `add_local_file`/`add_local_dir` `copy=True` semantics and the layer cache key are the behaviour we must keep, and a Dockerfile would add a second build system.
- **Put raw shell in `run:` for every install.** Rejected: version pins would be copied into command strings and drift from `versions`.
- **Move `T3_PATCH_SCRIPT` into YAML.** Rejected: it is an editable byte patch with its own tests, not image tooling.
- **Leave the optional layers in Python for a later change.** Rejected by the operator: the image is reviewed as one manifest.

## Consequences

- Adding a tool, an apt package, a version pin or an install step is one manifest edit. `_base.py` no longer contains the apt list, the env map or the install strings.
- A malformed manifest fails when `shared.image` loads: unknown fields, duplicate keys, duplicate tool names or install paths, unknown version references, a missing tool source, or a duplicate layer id or rank.
- The manifest ships as package data (`shared.image = ["*.yaml"]`), so the Factory Backend and release tarballs can load it.
- `shared/yaml_loader.py` now owns duplicate-key rejection for both the manifest and the Orchestration Spec.
- The optional layers' existing byte patches and computed values remain Python, which is why the manifest is not a complete description of every byte in the image.

## Verification

`pytest` covers the manifest schema and loading tests, the unchanged golden command and layer fixtures, and the generated documentation block. A live Modal VM sandbox built from the manifest with every optional layer and every startup stage ran on 2026-12-05: all seven stage checks (T3 Code, XFCE, React Native, Modal tooling, browser, SOPS and Cloudflare Tunnel) became ready, the repository clone and Docker daemon passed, a Filesystem Snapshot captured and restored with the workspace intact, and both sandboxes were terminated. The stock `sandboxes/scripts/test_live_sandbox.py` originally checked stage readiness once immediately after the repository clone and reported a false T3 miss; it now polls the selected checks against one shared `--stage-timeout` deadline, and the fixed `--all-stages` run passed all seven stages on the same image.
