# ADR 0231: Playwright Runs From a Companion Image, Not the Environment Image

**Status**: Accepted (operator decisions, 2026-12-21); implemented in the repository on 2026-12-21. Amends [ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) decisions 2 and 5 (the unconditional `browser` layer and the image's contents), and [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md) decision 1 (a second public Docker Hub repository). Builds on [ADR 0061](0061-t3-code-browser-headless-shell-and-sandbox-environment.md) (the T3 Code browser is ready at launch), [ADR 0162](0162-the-sandbox-image-is-declared-in-one-manifest.md) (one Image Manifest), and [ADR 0189](0189-workstation-context-and-openshell-sandboxes.md) (the Workstation Context tells an agent where it runs).

Every Development Sandbox pulls the published environment image, and that image bundles Playwright's Chromium and the system libraries it needs through the unconditional `browser` layer (`uvx playwright install --with-deps chromium`). Most tasks never test in a browser, so every launch pays for a browser it rarely uses. The T3 Code preview browser is a different component: T3 downloads its own `chrome-headless-shell` into its home and `t3 browser setup` installs the system libraries and the Chrome sandbox profile. It does not read Playwright's cache, and it must stay ready at launch.

## Decisions

1. **Playwright is a companion image, not a layer.** The Image Manifest declares a `playwright_image` section: an Ubuntu 24.04 base, Node at the manifest's Node major, the npm `playwright` package at the pinned `playwright_version`, `playwright install --with-deps chromium` into `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright`, and a `/work` working directory. Its Dockerfile is generated from that section by `shared.image._playwright`. It is published as `docker.io/<owner>/software-factory-playwright` with the tag `playwright-<fingerprint>`, where the fingerprint is the sha256 of the generated Dockerfile. A tag is never overwritten ([ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) decision 5).
2. **The environment image keeps the T3 Code browser and drops Playwright.** The `browser` layer leaves the manifest, so the unconditional layers are `t3_opencode` and `t3_runtime`. The base image keeps the system libraries the T3 Code browser needs. Modal's adapter still runs `/opt/t3/t3 browser setup`, and the `browser` launch effect still sets `ENABLE_BROWSER=1`, so T3 preview is ready at launch as before.
3. **No sandbox pulls the Playwright image at creation.** A launch never references it. The Workstation Context carries its reference, so an agent knows the image exists and how to use it.
4. **Agents test with the T3 Code browser first.** The Workstation Context tells an agent to use the `preview_*` tools by default. It names the Playwright image for the cases where the T3 Code browser cannot meet a requirement, or where the tools Playwright provides would take too long to replace. The image runs as a temporary container with the workspace mounted (`docker run --rm --ipc=host --network host -v "$PWD:/work" -w /work <image> <command>`), and results stay in the workspace. Where Docker is not available, the context states that the image cannot run in that workstation, and the agent reports that instead of substituting another browser.
5. **The default agent configuration does not configure a Playwright MCP server.** The OpenCode `playwright` MCP entry, which assumed a local Playwright with a Google Chrome channel, is removed. The `chrome-devtools` entry is unchanged.
6. **CI publishes both images through one action.** The Development Sandbox Environment Image workflow gains a `playwright` variant. The composite action takes an `image` input, and `modal-sandbox openshell reference` and `context` take `--image playwright`. The companion image's smoke check starts Chromium through Playwright. Publication stays a manual `workflow_dispatch` run ([ADR 0179](0179-github-workflows-run-only-by-manual-dispatch.md)); the Docker Hub repository is made public once, as [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md) requires.
7. **Release manifests do not pin the companion image yet.** [ADR 0221](0221-docker-hub-is-the-only-published-environment-image-registry.md) pins the two environment entries. Adding a pinned entry for the companion image is a follow-up.

## Alternatives

- **Keep the browser layer behind a launch option.** Rejected. The agent, not the launch form, knows when a test needs Playwright, and the T3 Code browser covers most cases without it.
- **Install Playwright into the running sandbox on demand.** Rejected for this increment. It needs apt and network permissions in every backend, and OpenShell's policy denies general browser destinations. The container path works where Docker is available.
- **Move the T3 Code browser out of the basic image as well.** Rejected by the operator: T3 preview would stop being ready at launch.
- **Layer the companion image on the environment image.** Rejected. It would carry every development tool into the image that exists to run one browser.
- **Build from a third-party Playwright base image.** Rejected. It adds a large base the factory does not control and a second place that fixes the Playwright version.

## Consequences

- The environment image no longer carries Chromium, its libraries, or the Playwright cache. Its fingerprint changes, so the Environment Image workflow must publish the new tag before a launch from this commit succeeds ([ADR 0201](0201-one-published-environment-image-for-all-development-sandboxes.md) consequences).
- The companion image is larger than the browser layer alone, because it carries Node. It is pulled only when an agent runs it.
- Playwright and Chromium are pinned by `playwright_version`. A project's own `@playwright/test` must match that version to find the browser inside the container; the agent checks the version before it runs the tests.
- Only sandboxes with Docker can run the companion image: the Modal VM Sandbox. Modal gVisor, OpenShell, and Docker Cloud sandboxes report it as unavailable.

## Verification

- `sandboxes/tests/test_openshell/test_playwright_image.py` covers the generated Dockerfile, the pinned version, the fingerprint tag, the repository, the build context, and the CLI reference.
- `sandboxes/tests/test_openshell/test_image.py` checks that the environment image carries no Playwright cache and that its base cleans the uv cache it fills.
- `sandboxes/tests/test_openshell/test_image_workflow.py` pins the three variants and the Chromium smoke check.
- `sandboxes/tests/test_workstation/test_playwright_context.py` covers the Workstation Context block, the Docker availability line, and the environment round trip.
- `sandboxes/tests/test_sandbox/test_launch_options_pins.py` records the reference in each pinned launch.
- Local builds of the environment image and the companion image were run and measured. Publishing both to Docker Hub is an operator-run workflow dispatch.
