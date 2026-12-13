"""Modal's adapter on the one published environment image (ADR 0201).

The environment image already carries the base and the unconditional layers
(`t3_opencode`, `browser`, `t3_runtime`). Modal adds only what is specific to
its runtime: the T3 browser profile setup, and the optional capability layers
the Launch Options request (`modal_tooling`, `react_native`, `xfce`).
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial

import modal

from ._base import add_local_files_if_present, environment_image
from ._dockerfile import DEFAULT_LAYERS, ENVIRONMENT_LAYERS
from ._manifest import FileSpec, LayerSpec, manifest
from ._render import render_steps
from ._versions import VERSION_CONTEXT


def _layer(layer_id: str) -> LayerSpec:
    return next(layer for layer in manifest.layers if layer.id == layer_id)


def _file(layer_id: str, name: str) -> FileSpec:
    return next(staged for staged in _layer(layer_id).files if staged.name == name)


LOCAL_CODEXPROFILE = _file("t3_opencode", "codexprofile").source
REMOTE_CODEXPROFILE = _file("t3_opencode", "codexprofile").install
LOCAL_CLAUDEPROFILE = _file("t3_opencode", "claudeprofile").source
REMOTE_CLAUDEPROFILE = _file("t3_opencode", "claudeprofile").install
LOCAL_T3_KEYBINDINGS = _file("t3_runtime", "t3-keybindings").source
REMOTE_T3_KEYBINDINGS = _file("t3_runtime", "t3-keybindings").install
LOCAL_T3_WRAPPER = _file("t3_runtime", "t3-wrapper").source
REMOTE_T3_WRAPPER = _file("t3_runtime", "t3-wrapper").install

# Modal runs containers as root and can load the AppArmor profile T3's browser setup writes.
# OpenShell's unprivileged sandbox cannot, so its startup disables Chrome's sandbox instead.
MODAL_ADAPTER_COMMANDS: tuple[str, ...] = ("/opt/t3/t3 browser setup",)


@dataclass(frozen=True)
class Layer:
    """One optional image layer: what it adds to the image and the PATH entries it contributes."""

    id: str
    rank: int
    apply: Callable[[modal.Image], modal.Image]
    path_prefixes: tuple[str, ...] = ()


def _apply_layer(layer: LayerSpec, image: modal.Image) -> modal.Image:
    """Applies one manifest layer in the order the cached image was built."""
    if layer.env:
        image = image.env(dict(layer.env))
    if layer.apt:
        image = image.apt_install(*layer.apt)
    commands = render_steps(layer.install, VERSION_CONTEXT)
    if commands:
        image = image.run_commands(*commands)
    if layer.files:
        image = add_local_files_if_present(
            image, [(staged.source, staged.install) for staged in layer.files]
        )
    return image


def _t3_runtime_layer(image: modal.Image) -> modal.Image:
    return _apply_layer(_layer("t3_runtime"), image)


# The order the layers are applied in is the order of their commands in the cached image: it is a fact of its
# own, so it is the `rank`, not the order of the Launch Options.
OPTIONAL_LAYERS: tuple[Layer, ...] = tuple(
    Layer(layer.id, layer.rank, partial(_apply_layer, layer), layer.path_prefixes)
    for layer in sorted(manifest.layers, key=lambda layer: layer.rank)
)
OPTIONAL_LAYER_IDS: tuple[str, ...] = tuple(layer.id for layer in OPTIONAL_LAYERS)


def build_sandbox_image(
    *,
    modal_tooling: bool = False,
    react_native: bool = False,
    xfce: bool = False,
    environment_ref: str | None = None,
    environment_owner: str | None = None,
    environment_layers: Iterable[str] = DEFAULT_LAYERS,
) -> modal.Image:
    """Builds a customized sandbox image on top of the published environment image."""
    from sandbox.launch_options import (
        image_layers,  # read when called: the registry imports this package
    )

    requested = {"modal": modal_tooling, "react_native": react_native, "xfce": xfce}
    enabled = image_layers(name for name, on in requested.items() if on)
    image = environment_image(
        layers=environment_layers,
        owner=environment_owner,
        reference=environment_ref,
    )
    image = image.run_commands(*MODAL_ADAPTER_COMMANDS)
    path_prefixes: list[str] = []
    for layer in sorted(OPTIONAL_LAYERS, key=lambda layer: layer.rank):
        if layer.id in enabled and layer.id not in ENVIRONMENT_LAYERS:
            image = layer.apply(image)
            path_prefixes.extend(layer.path_prefixes)

    if path_prefixes:
        image = image.env({"PATH": ":".join(path_prefixes) + ":${PATH}"})

    return image
