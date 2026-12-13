"""The Shared Base Image is a published OCI image, built once for every backend (ADR 0201).

The Dockerfile and its fingerprint live in `_dockerfile.py`. This module keeps
the manifest-derived constants and resolves the published digest a launch pins.
"""

from collections.abc import Iterable
from pathlib import Path

import modal

from ._dockerfile import DEFAULT_LAYERS, published_repository, published_tag
from ._manifest import UvToolStep, manifest
from ._paths import SHARED_DIR
from ._registry import RegistryError, published_digest
from ._render import render_step, render_steps
from ._versions import VERSION_CONTEXT

SHARED_SSH_PUB_KEY = SHARED_DIR / "ssh-key.pub"

UV_TOOL_DIR = manifest.base.env["UV_TOOL_DIR"]
UV_TOOL_BIN_DIR = manifest.base.env["UV_TOOL_BIN_DIR"]

BASE_IMAGE_ENV: dict[str, str] = dict(manifest.base.env)
BASE_IMAGE_APT_PACKAGES: tuple[str, ...] = tuple(manifest.base.apt)
BASE_RUN_COMMANDS: tuple[str, ...] = render_steps(
    manifest.base.install, VERSION_CONTEXT
)


def _single_step(step_type, **match) -> tuple[str, ...]:
    """Renders the one base install step of `step_type` that matches."""
    for step in manifest.base.install:
        if isinstance(step, step_type) and all(
            getattr(step, key) == value for key, value in match.items()
        ):
            return render_step(step, VERSION_CONTEXT)
    raise ValueError(f"manifest has no {step_type.__name__} step matching {match}")


RUFF_INSTALL_COMMAND = _single_step(UvToolStep, name="ruff")[0]


def load_ssh_pub_key() -> str:
    """Loads SSH public key content from shared/ssh-key.pub.

    Raises FileNotFoundError if the shared public key is missing."""
    if not SHARED_SSH_PUB_KEY.exists():
        raise FileNotFoundError(f"SSH public key not found at {SHARED_SSH_PUB_KEY}.")
    return SHARED_SSH_PUB_KEY.read_text().strip()


def add_local_files_if_present(
    image: modal.Image, files: Iterable[tuple[Path | str, str]]
) -> modal.Image:
    """Conditionally stages existing local files into a Modal image."""
    for local_path, remote_path in files:
        if Path(local_path).exists():
            image = image.add_local_file(local_path, remote_path, copy=True)
    return image


def environment_reference(
    *, layers: Iterable[str] = DEFAULT_LAYERS, owner: str | None = None
) -> str:
    """The public GHCR reference of the environment image for these layers.

    A launch refuses rather than building when the tag is not published (ADR 0192, ADR 0201).
    """
    if owner is None:
        from sandbox.deployments._ghcr import resolve_ghcr_coordinates

        owner = resolve_ghcr_coordinates()[0]
    repository = published_repository(owner)
    tag = published_tag(layers=layers)
    try:
        digest = published_digest(repository, tag)
    except RegistryError as exc:
        raise RuntimeError(
            f"The Development Sandbox environment image could not be checked on GHCR. {exc} Retry shortly."
        ) from None
    if digest is None:
        raise RuntimeError(
            "The Development Sandbox environment image for this Factory revision is not published on GHCR. "
            "Run the Development Sandbox Environment Image workflow for this revision, make its package public, "
            f"then retry. A launch never builds it ({repository}:{tag})."
        )
    return f"{repository}@{digest}"


def environment_image(
    *,
    layers: Iterable[str] = DEFAULT_LAYERS,
    owner: str | None = None,
    reference: str | None = None,
) -> modal.Image:
    """The published environment image, pinned to its registry digest."""
    return modal.Image.from_registry(reference or environment_reference(layers=layers, owner=owner))
