"""The Playwright companion image (ADR 0231).

Playwright, its matching Chromium and the libraries Chromium needs are published as their own public Docker Hub
repository, not as a layer of the Development Sandbox environment image. No sandbox pulls it at creation. An agent
runs it as a temporary container, with the workspace mounted, when the T3 Code browser cannot meet a testing
requirement. The Dockerfile is generated from the `playwright_image` section of the Image Manifest, so the tag is the
fingerprint of that section's commands and pinned versions; a tag is never overwritten.
"""

from __future__ import annotations

import hashlib
import io
import tarfile

from ._dockerfile import DOCKER_HUB, _apt_install, _run, resolve_owner
from ._manifest import manifest
from ._render import render_steps
from ._versions import VERSION_CONTEXT

PLAYWRIGHT_REPOSITORY = "software-factory-playwright"
_TAG_PREFIX = "playwright-"


def playwright_dockerfile() -> str:
    """The complete Dockerfile of the Playwright image, generated from the manifest."""
    spec = manifest.playwright_image
    steps = [
        _apt_install(spec.apt),
        *render_steps(spec.install, VERSION_CONTEXT),
        "rm -rf /var/lib/apt/lists/* /root/.npm",
    ]
    parts = [
        "# Generated from sandboxes/shared/image/manifest.yaml by shared.image._playwright.",
        "# Do not edit by hand: edit the manifest and regenerate the build context.",
        f"FROM {spec.registry}",
        *(f"ENV {key}={value}" for key, value in spec.env.items()),
        _run(steps),
        f"WORKDIR {spec.workdir}",
        'CMD ["playwright", "--version"]',
        "",
    ]
    return "\n".join(parts)


def playwright_fingerprint() -> str:
    """The identity of the Playwright image: a sha256 over the Dockerfile it is built from."""
    return hashlib.sha256(playwright_dockerfile().encode("utf-8")).hexdigest()


def playwright_tag() -> str:
    """The registry tag of the Playwright image, named by its fingerprint."""
    return f"{_TAG_PREFIX}{playwright_fingerprint()}"


def playwright_published_repository(owner: str | None = None) -> str:
    """The public Docker Hub repository of the Playwright image for one namespace."""
    namespace = (owner or resolve_owner()).strip().lower()
    return f"{DOCKER_HUB}/{namespace}/{PLAYWRIGHT_REPOSITORY}"


def playwright_reference(owner: str | None = None) -> str:
    """The full reference a sandbox names: the repository and the fingerprint tag of this manifest revision."""
    return f"{playwright_published_repository(owner)}:{playwright_tag()}"


def playwright_build_context() -> bytes:
    """A gzipped tar holding only the Dockerfile; the Playwright image copies no repository file."""
    text = playwright_dockerfile().encode("utf-8")
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        info = tarfile.TarInfo("Dockerfile")
        info.size = len(text)
        archive.addfile(info, io.BytesIO(text))
    return output.getvalue()
