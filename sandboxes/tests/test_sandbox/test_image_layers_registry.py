"""The optional image layers are declared by the Launch Options that add them (ADR 0150 decision 5)."""

import dataclasses

import pytest

from sandbox.launch_options import LAUNCH_OPTIONS, UNCONDITIONAL_EFFECTS, active_options, image_layers, validate_options
from shared.image import OPTIONAL_LAYER_IDS, OPTIONAL_LAYERS


def _with(name: str, **changes) -> list:
    return [dataclasses.replace(option, **changes) if option.name == name else option for option in LAUNCH_OPTIONS]


def test_image_layers_come_from_the_options_that_add_them_and_those_they_imply():
    # The browser effect still sets ENABLE_BROWSER for the T3 Code browser; Playwright is not a layer (ADR 0231).
    unconditional = {"t3_opencode", "t3_runtime"}
    assert image_layers([]) == unconditional
    assert image_layers(["modal"]) == unconditional | {"modal_tooling"}
    assert image_layers(["xfce", "react_native"]) == unconditional | {"xfce", "react_native"}
    assert {item.name for item in UNCONDITIONAL_EFFECTS} == {"t3", "browser"}


def test_every_optional_image_layer_belongs_to_exactly_one_option():
    owned = [layer for option in (*LAUNCH_OPTIONS, *UNCONDITIONAL_EFFECTS) for layer in option.image_layers]
    assert sorted(owned) == sorted(OPTIONAL_LAYER_IDS)


def test_layers_are_applied_in_the_rank_order_of_the_cached_image():
    assert [layer.id for layer in sorted(OPTIONAL_LAYERS, key=lambda layer: layer.rank)] == [
        "react_native", "t3_opencode", "modal_tooling", "t3_runtime", "xfce",
    ]
    assert OPTIONAL_LAYER_IDS == ("react_native", "t3_opencode", "modal_tooling", "t3_runtime", "xfce")
    assert len({layer.rank for layer in OPTIONAL_LAYERS}) == len(OPTIONAL_LAYERS)


def test_a_bad_image_layer_is_rejected():
    with pytest.raises(ValueError, match="unknown image layer 'nope'"):
        validate_options(_with("modal", image_layers=("nope",)))
    with pytest.raises(ValueError, match="belongs to no option"):
        validate_options(_with("modal", image_layers=()))
    with pytest.raises(ValueError, match="duplicate image layer owner"):
        validate_options(_with("modal", image_layers=("modal_tooling", "t3_opencode")))
